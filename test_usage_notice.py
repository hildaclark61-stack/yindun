"""Explicit acknowledgement, cancellation, persistence and changed-notice handling."""
import json
from pathlib import Path
import tempfile
import tkinter as tk
from unittest.mock import patch

import usage_notice as notice
import rules


def test():
    root=tk.Tk()
    root.withdraw()
    try:
        with tempfile.TemporaryDirectory() as folder, patch.object(rules,'DEFAULTS_PATH',Path(folder)/'rules.json'):
            text=notice.notice_text()
            assert '100%' in text and '依法不得' in text and '未加密' in text
            assert not notice.acknowledged(text)
            dialog=notice.NoticeDialog(root,text)
            assert dialog.continue_button.instate(['disabled'])
            dialog.confirm()
            assert not dialog.accepted and not notice.state_path().exists()
            dialog.window.destroy()
            assert not notice.acknowledged(text)
            dialog=notice.NoticeDialog(root,text)
            dialog.read.set(True)
            dialog.update_button()
            assert dialog.continue_button.instate(['!disabled'])
            dialog.confirm()
            assert dialog.accepted and notice.acknowledged(text)
            saved=json.loads(notice.state_path().read_text(encoding='utf-8'))
            assert set(saved)=={'notice_sha256','software_version','acknowledged_at'}
            with patch.object(notice,'NoticeDialog',side_effect=AssertionError('Must not prompt again')):
                assert notice.ensure_acknowledged(root)
            assert not notice.acknowledged(text+' revised')
            notice.state_path().write_text('{broken',encoding='utf-8')
            assert not notice.acknowledged(text)
            # Closing the prompt must not count as acknowledgement.
            original=notice.NoticeDialog
            def cancel(parent,text):
                result=original(parent,text)
                parent.after_idle(result.window.destroy)
                return result
            with patch.object(notice,'NoticeDialog',side_effect=cancel):
                assert not notice.ensure_acknowledged(root)
            with patch.object(notice,'notice_text',side_effect=FileNotFoundError), patch.object(notice.messagebox,'showerror') as error:
                assert not notice.ensure_acknowledged(root)
                error.assert_called_once()
    finally:
        root.destroy()
    print('PASS: explicit unchecked consent; dismissal records no acknowledgement; local notice hash/version/time only; unchanged notice skipped; revised/corrupt record prompts again')


if __name__=='__main__':
    test()
