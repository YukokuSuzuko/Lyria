"""Official Releases, semantic ordering, and explicit browser consent."""
from copy import deepcopy
import threading
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices
from lyricsync import software_update as updater
from desktop_qt.software_update_dialog import UpdateController
from test_qt_entry_initialization_dev5 import bridge, wait

def release(tag='v0.6.9',beta=True):
    name=f'Lyria-{tag}-Beta-Setup-x64.exe'
    return dict(tag_name=tag,draft=False,prerelease=beta,body='<b>本地演练说明</b>',assets=[
        dict(name=name,state='uploaded',browser_download_url=updater.installer_url(tag,name))])

def test_semver_prereleases_skip_versions_and_missing_assets():
    old=release('v0.3.4')
    result=updater.select_release([release('v0.10.0-beta.2'),old,release('v0.10.0-beta.10'),
        dict(release('v9.0.0'),draft=True),dict(release('v8.0.0'),assets=[])])
    assert result.tag=='v0.10.0-beta.10' and result.state=='available'
    assert updater.select_release([release('v0.10.0-beta.10'),release('v0.10.0')]).tag=='v0.10.0'
    assert updater.select_release([old]).state=='current'
    assert updater.select_release([]).state=='no_release'
    assert updater.version_key('v01.3.4') is None

@pytest.mark.parametrize('url',[
    'https://example.com/file.exe','https://github.com/another/repo/releases/download/v0.6.9/file.exe',
    'https://github.com/YukokuSuzuko/Lyria/releases/download/v0.6.9/Lyria-v0.6.9-Beta-Setup-x64.exe?target=other',
    'file:///C:/test.exe','https://user@github.com/YukokuSuzuko/Lyria'])
def test_untrusted_asset_url_is_ignored(url):
    value=release();value['assets'][0]['browser_download_url']=url
    assert updater.select_release([value]).state=='no_release'
    assert not updater.installer_url('../v0.6.9','foo.exe')

def test_pagination_network_limit_and_empty():
    calls=[]
    def pages(i):
        calls.append(i)
        return [release('v0.3.4')]*100 if i==1 else [release('v0.7.1')]
    assert updater.check_releases(fetch=pages).tag=='v0.7.1' and calls==[1,2]
    for exc,expected in ((OSError(),'unavailable'),(PermissionError(),'rate_limited')):
        def fail(i):raise exc
        assert updater.check_releases(fetch=fail).state==expected
    assert updater.check_releases(fetch=lambda i:[]).state=='no_release'

def test_windows_automatic_manual_and_one_download_click(bridge,monkeypatch):
    service=bridge.updates
    main=threading.get_ident()
    threads=[];opened=[]
    def check(cancel):
        threads.append(threading.get_ident())
        return updater.select_release([release('v0.8.7')])
    service.checker=check
    monkeypatch.setattr(QDesktopServices,'openUrl',lambda url:opened.append(url.toString()) or True)
    service.start()
    wait(lambda:service.dialog is not None and service.dialog.isVisible())
    d=service.dialog
    assert len(threads)==1 and threads[0]!=main and not opened
    assert d.notes.toPlainText()=='<b>本地演练说明</b>' and d.download.isVisible()
    assert d.title.textFormat()==Qt.PlainText
    d.download.click()
    assert opened==[updater.installer_url('v0.8.7','Lyria-v0.8.7-Beta-Setup-x64.exe')]
    d.auto.setChecked(False);d.close()
    other=UpdateController(bridge,checker=check)
    assert not other.automatic
    other.check(automatic=True)
    assert not other.running
    assert bridge.command('software.update',{})
    d.check_btn.click()
    wait(lambda:not service.running)
    assert len(threads)==2 and len(opened)==1
    other.stop()
