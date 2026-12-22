"""Chat toolbar must own robot selector and speaking actions, not hidden settings."""
from pathlib import Path
from bs4 import BeautifulSoup
from fastapi.testclient import TestClient
from src.web.app import app
ROOT=Path(__file__).resolve().parents[1]

def parsed():
    return BeautifulSoup((ROOT/'src/web/templates/robot_chat.html').read_text('utf-8'),'html.parser')

def test_robot_device_and_speaking_controls_are_in_visible_chat():
    soup=parsed()
    chat=soup.select_one('section.chat')
    assert chat is not None
    toolbar=chat.select_one(':scope > div.rb-chat-device-toolbar')
    assert toolbar is not None
    assert toolbar.select_one('select#robot') is not None
    assert toolbar.select_one('#robotStatus') is not None
    assert toolbar.select_one('button#refresh') is not None
    assert toolbar.select_one('a.rb-connect-link[href="/robot"]') is not None
    assert toolbar.select_one('details#rbVoiceControls') is not None
    assert toolbar.select_one('button#start') is not None
    assert toolbar.select_one('button#directListen') is not None
    assert toolbar.select_one('input#speak') is not None
    assert toolbar.find_previous_sibling('header',class_='rb-chat-head') is not None

def test_settings_remains_for_advanced_options_and_voice_simulator():
    soup=parsed()
    settings=soup.select_one('aside#robotSettings')
    assert settings.select_one('#grade') is not None
    assert settings.select_one('#asrLanguage') is not None
    assert settings.select_one('#simulatorPanel') is not None
    assert settings.select_one('#advancedSettings') is not None
    assert not settings.select_one('#robot')
    assert not settings.select_one('#rbVoiceControls')

def test_single_ids_retain_javascript_handler_contract():
    soup=parsed()
    for ident in ('robot','robotStatus','refresh','start','directListen','rbVoiceControls',
                  'simulatorPanel','voiceHint','speak','stop','toggleSettings','question','send'):
        assert len(soup.select('[id="'+ident+'"]'))==1,ident
    css=soup.select_one('link[href^="/static/css/robot-chat-device-toolbar.css"]')
    assert css is not None

def test_robot_chat_page_serves_relocated_toolbar_and_css():
    with TestClient(app) as client:
        response=client.get('/robot/chat')
        assert response.status_code==200
        assert 'rb-chat-device-toolbar' in response.text
        stylesheet=client.get('/static/css/robot-chat-device-toolbar.css')
        assert stylesheet.status_code==200
        assert '.rb-chat-device-toolbar' in stylesheet.text
