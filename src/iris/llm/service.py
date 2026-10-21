"""统一的 LLM Provider 入口。

其他模块（wiki/analysis/evaluation/trello 等）通过此服务获取 LLM 能力，
避免各自创建 EnvironmentConfiguredLLMProvider 的重复模式。
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from iris.config.loader import ConfigBundle
from iris.llm import (
    EnvironmentConfiguredLLMProvider,
    LLMProviderError,
    LLMRequest,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class GenerationResult:
    """LLM 生成结果：包含文本和调用元数据。"""

    text: str
    selected_role: str = ""
    provider: str = ""
    model: str = ""
    api_base_url: str = ""
    matched_rule: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0


class LLMService:
    """统一的 LLM 入口服务。

    封装 EnvironmentConfiguredLLMProvider 的创建和使用，
    提供便捷的 generate / generate_multimodal 方法。
    内置基于 prompt hash 的磁盘缓存，避免确定性调用（temperature=0）重复请求 API。
    """

    def __init__(self, config: ConfigBundle):
        self._config = config
        self._provider = EnvironmentConfiguredLLMProvider(config)
        from iris.llm.cache import LLMResponseCache
        config_root = getattr(config, "root", None)
        cache_root = Path(config_root) / "data" if isinstance(config_root, (str, Path)) else None
        self._cache = LLMResponseCache(cache_root)
        # 来源标记：环境变量 IRIS_CALL_SOURCE 或默认 "cli"
        self._source = os.environ.get("IRIS_CALL_SOURCE", "cli")

    # ── Provider 访问 ──────────────────────────────────────────────

    def get_provider(self) -> EnvironmentConfiguredLLMProvider:
        """获取完整的 provider 实例（高级用法：自定义 route_context 等）。"""
        return self._provider

    def routing_candidates(
        self, route_context: Dict[str, Any], *, multimodal: bool = False,
    ) -> List[Dict[str, str]]:
        """Return ordered routing candidates without credentials.

        Selection follows the provider's actual fallback chain. This method does
        not invoke a model or change the active model. Callers owning a durable
        attempt budget can select a candidate and use the exact-call APIs.
        """
        decision = self._provider._router.route(dict(route_context))
        candidates = []
        seen = set()
        for role, model_id, config in self._provider._build_fallback_chain(decision):
            if multimodal and not config.get("multimodal", False):
                continue
            if not config.get("enabled", True) or (role, model_id) in seen:
                continue
            seen.add((role, model_id))
            candidates.append({
                "role": role, "model_id": model_id,
                "model": str(config.get("model", "")),
                "provider": str(config.get("provider", "")),
                "matched_rule": decision.matched_rule,
            })
        return candidates

    # ── 缓存访问 ────────────────────────────────────────────────────

    def _cache_context(self, ctx: Dict[str, Any]) -> Dict[str, Any]:
        """配置只以摘要进入缓存身份，不落盘凭证。"""
        import hashlib
        import json
        config = getattr(self._config, "llm", {})
        if hasattr(config, "model_dump"):
            config = config.model_dump()
        fingerprint = hashlib.sha256(json.dumps(config, sort_keys=True, default=str).encode()).hexdigest()
        return {**ctx, "_config_fingerprint": fingerprint}

    def _check_cache(
        self,
        prompt: str,
        ctx: Dict[str, Any],
        force_model: Optional[str],
        temperature: Optional[float],
        max_tokens: Optional[int] = None,
        extra_body: Optional[Dict[str, Any]] = None,
    ) -> Optional[GenerationResult]:
        """检查缓存并返回命中结果，未命中返回 None。"""
        ctx = self._cache_context(ctx)
        cached = self._cache.get(prompt, ctx, force_model, temperature, max_tokens, extra_body)
        if cached is None:
            return None
        return GenerationResult(
            text=cached["text"],
            selected_role=cached.get("selected_role", ""),
            provider=cached.get("provider", ""),
            model=cached.get("model", ""),
            api_base_url=cached.get("api_base_url", ""),
            matched_rule=cached.get("matched_rule", ""),
            prompt_tokens=cached.get("prompt_tokens", 0),
            completion_tokens=cached.get("completion_tokens", 0),
        )

    def get_cache_stats(self) -> "Dict[str, Any]":
        """返回 LLM 响应缓存统计信息（命中/未命中/命中率）。"""
        return self._cache.stats()

    def clear_cache(self) -> int:
        """清空 LLM 响应缓存，返回删除条目数。"""
        return self._cache.clear()

    # ── 文本生成 ───────────────────────────────────────────────────

    def generate(
        self,
        prompt: str,
        route_context: Optional[Dict[str, Any]] = None,
        *,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        max_retries: Optional[int] = None,
        force_model: Optional[str] = None,
        extra_body: Optional[Dict[str, Any]] = None,
        use_cache: bool = False,
        _deadline: Optional[float] = None,
    ) -> GenerationResult:
        """调用 LLM 生成文本。

        Args:
            prompt: 输入提示词
            route_context: 路由上下文（默认 {"input_type": "text", "task_type": "qa"}）
            temperature: 温度参数。为 0 时启用响应缓存（确定性输出）
            max_tokens: 最大输出 token
            max_retries: 重试次数
            force_model: 强制使用指定模型名称，跳过路由规则
            extra_body: 透传给 LLM API 的额外参数（如 thinking: disabled）
            use_cache: 显式启用缓存（非 t=0 时如需缓存可设为 True）
            _deadline: 内部参数，降级链总超时 Unix 时间戳（实时场景限制总等待时间）

        Returns:
            GenerationResult：包含生成文本和调用元数据
        """
        ctx = dict(route_context or {"input_type": "text", "task_type": "qa", "complexity": "standard"})
        ctx.setdefault("source", self._source)  # 注入来源标记（CLI / Skill）

        # deadline 场景不读缓存（实时场景输入不同，缓存命中率低）
        _should_cache = (temperature == 0 or use_cache) and _deadline is None
        if _should_cache:
            hit = self._check_cache(prompt, ctx, force_model, temperature, max_tokens, extra_body)
            if hit is not None:
                return hit

        request = LLMRequest(
            prompt=prompt, route_context=ctx,
            extra_body=extra_body,
        )
        try:
            response = self._provider.generate(
                request,
                temperature=temperature,
                max_tokens=max_tokens,
                max_retries=max_retries,
                force_model=force_model,
                _deadline=_deadline,
            )
            result = GenerationResult(
                text=response.text,
                selected_role=response.selected_role or "",
                provider=response.provider or "",
                model=response.model or "",
                api_base_url=response.api_base_url or "",
                matched_rule=response.matched_rule or "",
                prompt_tokens=response.prompt_tokens,
                completion_tokens=response.completion_tokens,
            )
            # 确定性调用：写入缓存
            if _should_cache:
                self._cache.put(prompt, self._cache_context(ctx), force_model, response, temperature, max_tokens, extra_body)
            return result
        except LLMProviderError as exc:
            logger.error("LLM 文本生成失败: %s", exc)
            raise

    # ── 多模态生成 ─────────────────────────────────────────────────

    def generate_multimodal(
        self,
        content_parts: List[Dict[str, Any]],
        route_context: Optional[Dict[str, Any]] = None,
        *,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        max_retries: Optional[int] = None,
    ) -> str:
        """调用多模态 LLM 生成文本。

        Args:
            content_parts: 多模态内容列表（text / image_url 等）
            route_context: 路由上下文（默认 multimodal 路由）
            temperature: 温度参数
            max_tokens: 最大输出 token（None 时从模型配置读取默认值）
            max_retries: 重试次数

        Returns:
            生成文本
        """
        ctx = dict(route_context or {
            "input_type": "multimodal",
            "task_type": "image_understanding",
            "complexity": "complex",
        })
        ctx.setdefault("source", self._source)  # 注入来源标记（CLI / Skill）
        try:
            return self._provider.generate_multimodal(
                content_parts,
                ctx,
                temperature=temperature,
                max_tokens=max_tokens,
                max_retries=max_retries,
            )
        except LLMProviderError as exc:
            logger.error("LLM 多模态生成失败: %s", exc)
            raise

    # ── 精确模型调用（跳过路由/降级链） ──────────────────────────

    def generate_as(
        self,
        role: str,
        model_id: str,
        prompt: str,
        route_context: Optional[Dict[str, Any]] = None,
        *,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        max_retries: Optional[int] = None,
        extra_body: Optional[Dict[str, Any]] = None,
        _deadline: Optional[float] = None,
    ) -> GenerationResult:
        """精确调用指定 (role, model_id) 的模型，跳过路由/降级链。

        与 generate(force_model=...) 的区别：force_model 按 model 字段做
        字符串匹配，当多个 model_id 复用同一 model 字段时存在歧义。
        本方法按 (role, model_id) 精确定位，适用于需要点名调用具体模型的
        场景（如多模型对抗游戏）。调用失败不降级，直接抛出异常。

        Args:
            role: 模型角色（base_model / adv_model）
            model_id: 模型配置 ID（如 "deepseek-flash-zz"）
            prompt: 输入提示词
            route_context: 路由上下文（仅用于用量统计标注，不影响实际路由）
            temperature/max_tokens/max_retries: 同 generate()
            extra_body: 透传给 LLM API 的额外参数

        Returns:
            GenerationResult
        """
        ctx = dict(route_context or {"input_type": "text", "task_type": "qa"})
        ctx.setdefault("source", self._source)
        request = LLMRequest(prompt=prompt, route_context=ctx, extra_body=extra_body)
        try:
            response = self._provider.generate_as(
                role, model_id, request,
                temperature=temperature, max_tokens=max_tokens, max_retries=max_retries,
                **({"_deadline": _deadline} if _deadline is not None else {}),
            )
        except LLMProviderError as exc:
            logger.error("LLM 精确调用失败 (%s/%s): %s", role, model_id, exc)
            raise
        return GenerationResult(
            text=response.text,
            selected_role=response.selected_role or "",
            provider=response.provider or "",
            model=response.model or "",
            api_base_url=response.api_base_url or "",
            matched_rule=response.matched_rule or "",
            prompt_tokens=response.prompt_tokens,
            completion_tokens=response.completion_tokens,
        )

    def generate_multimodal_as(
        self,
        role: str,
        model_id: str,
        content_parts: List[Dict[str, Any]],
        route_context: Optional[Dict[str, Any]] = None,
        *,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        max_retries: Optional[int] = None,
        _deadline: Optional[float] = None,
    ) -> str:
        """精确调用指定 (role, model_id) 的多模态模型，跳过路由/降级链。

        Args 与 generate_multimodal() 相同，额外要求 role/model_id 精确定位。

        Returns:
            生成文本
        """
        ctx = dict(route_context or {
            "input_type": "multimodal",
            "task_type": "image_understanding",
        })
        ctx.setdefault("source", self._source)
        try:
            return self._provider.generate_multimodal_as(
                role, model_id, content_parts, ctx,
                temperature=temperature, max_tokens=max_tokens, max_retries=max_retries,
                **({"_deadline": _deadline} if _deadline is not None else {}),
            )
        except LLMProviderError as exc:
            logger.error("LLM 多模态精确调用失败 (%s/%s): %s", role, model_id, exc)
            raise

    # ── 异步文本生成 ───────────────────────────────────────────────

    async def generate_async(
        self,
        prompt: str,
        route_context: Optional[Dict[str, Any]] = None,
        *,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        force_model: Optional[str] = None,
        extra_body: Optional[Dict[str, Any]] = None,
        use_cache: bool = False,
    ) -> GenerationResult:
        """在线程池中适配同步 Provider，提供可等待的 LLM 文本生成。

        Args 与 generate() 相同。当前 Provider 协议为同步接口，因此该方法
        不阻塞事件循环，但不承诺原生异步 HTTP。
        """
        import asyncio

        ctx = dict(route_context or {"input_type": "text", "task_type": "qa", "complexity": "standard"})

        # 在默认 executor 中运行同步 generate（兼容现有 provider 实现）
        loop = asyncio.get_running_loop()
        try:
            result = await loop.run_in_executor(
                None,
                lambda: self.generate(
                    prompt, ctx,
                    temperature=temperature, max_tokens=max_tokens,
                    force_model=force_model,
                    extra_body=extra_body, use_cache=use_cache,
                ),
            )
            return result
        except LLMProviderError:
            raise

    # ── 快速访问（供已有习惯的旧代码过渡） ──────────────────────

    def get_base_model(self) -> EnvironmentConfiguredLLMProvider:
        """兼容旧接口：直接返回 provider 实例（推荐改用 get_provider）。"""
        return self._provider

    def get_adv_model(self) -> EnvironmentConfiguredLLMProvider:
        """兼容旧接口：直接返回 provider 实例（推荐改用 get_provider）。"""
        return self._provider
