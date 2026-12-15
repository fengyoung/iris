"""Ignore specific confirmed webmail card assets, not arbitrary remote figures."""
from iris.feishu.weekly_body import extract_current


def test_card_images_do_not_become_missing_figures():
    html = '''<p>本周内容</p><table class="preview_table"><tr><td>名片
    <img src="https://rescdn.qqmail.com/node/wwqy/qymng/style/images/sass/independent/card_verify.png">
    <img src="https://mail-online.nosdn.127.net/qiyelogo/defaultAvatar.png">
    <img src="https://exmail.qq.com/cgi-bin/setting_qrcode_card?person=test">
    <img src="https://example.com/qiyelogo/defaultAvatar.png"></td></tr></table>
    <p>正文<img src="https://exmail.qq.com/cgi-bin/setting_qrcode_card?topic=task"></p>'''
    extracted = extract_current({'body_html': html})
    assert len(extracted['images']) == 2
    assert '本周内容' in extracted['content'] and '名片' in extracted['content']
