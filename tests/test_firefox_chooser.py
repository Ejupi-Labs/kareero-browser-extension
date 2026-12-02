"""Focus and exact pathname readback inside the active native file chooser."""
import importlib.util
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


SOURCE = Path(__file__).resolve().parent / 'browser-qualification'
sys.path.insert(0, str(SOURCE))
SPEC = importlib.util.spec_from_file_location('chooser_journey', SOURCE / 'firefox-journey.py')
journey = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(journey)


class ActiveChooserTests(unittest.TestCase):
    def setUp(self):
        self.driver = journey.Driver.__new__(journey.Driver)
        self.dialog, self.entry = Mock(), Mock()
        self.driver.pid = 42
        self.path = '/tmp/owned/approved.xpi'
        self.driver.scope = {'xpiPath': self.path}
        self.driver.ax = SimpleNamespace(
            Role=SimpleNamespace(TEXT='text'),
            StateType=SimpleNamespace(FOCUSED='focused', SHOWING='showing', EDITABLE='editable', SENSITIVE='sensitive'),
            Text=SimpleNamespace(get_text=Mock(return_value=self.path)))
        self.entry.get_state_set().contains.return_value = True
        self.entry.get_role.return_value = 'text'
        self.entry.get_attributes.return_value = {'placeholder-text': 'Location'}
        self.entry.get_process_id.return_value = 42
        self.entry.get_parent.return_value = self.dialog
        self.entry.get_text_iface().get_character_count.return_value = len(self.path)
        self.driver.owned_chooser = Mock(return_value=(self.dialog, '2'))
        self.driver.shown = Mock(return_value=True)
        self.driver.readback_foreground = Mock(return_value='2')
        self.driver.rect = Mock(return_value=SimpleNamespace(x=1, y=1, width=80, height=20))
        self.expected = (self.entry, (1, 1, 80, 20), (1, 1, 80, 20), (0, 0, 100, 40), 0)
        self.driver.roots = Mock(side_effect=RuntimeError('background application subtree was replaced'))
        self.dialog.get_collection_iface.return_value = None

    def read(self, nodes):
        def contents(root):
            self.assertIs(root, self.dialog)
            return nodes
        self.driver.nodes = contents
        with patch.object(journey, 'address_client_geometry', return_value=(0, 0, 100, 40)):
            return self.driver.chooser_location(self.dialog, '2', '1', 'parent', 'AFTER', self.expected)

    def test_reads_the_same_focused_entry_when_background_content_is_replaced(self):
        self.assertEqual(self.read([self.entry]), self.expected[:4] + (len(self.path),))
        self.driver.roots.assert_not_called()
        self.driver.readback_foreground.assert_called_once_with('2')

    def test_changed_text_or_ambiguous_focus_inside_the_dialog_withholds_readback(self):
        with self.assertRaisesRegex(journey.Stop, 'CHOOSER_LOC_AFTER_AMBIGUOUS'):
            self.read([self.entry, Mock()])
        self.driver.ax.Text.get_text.return_value = self.path[:-1] + 'z'
        with self.assertRaisesRegex(journey.Stop, 'CHOOSER_LOC_AFTER_VALUE'):
            self.read([self.entry])
        self.driver.readback_foreground.assert_not_called()

    def test_collection_error_does_not_fall_back_to_background_or_submit(self):
        ax = self.driver.ax
        ax.Collection, ax.MatchRule, ax.StateSet = Mock(), Mock(), Mock()
        ax.CollectionMatchType = SimpleNamespace(ALL='all', ANY='any')
        ax.CollectionSortOrder = SimpleNamespace(CANONICAL='order')
        self.dialog.get_collection_iface.return_value = object()
        ax.Collection.get_matches.side_effect = RuntimeError('unavailable')
        with self.assertRaisesRegex(journey.Stop, 'CHOOSER_LOC_AFTER_AX'):
            self.read([self.entry])
        self.driver.roots.assert_not_called()
        self.driver.readback_foreground.assert_not_called()


if __name__ == '__main__':
    unittest.main()
