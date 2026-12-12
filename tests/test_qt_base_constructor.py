"""Tests that every dialog is one Qt object.

A dialog that calls the Qt base constructor twice leaves an orphan Qt dialog behind. Once the Python
dialog is freed, walking the top level widgets from Python can end QualCoder.
"""

import ast
import builtins
import os
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase

builtins._ = getattr(builtins, '_', lambda value: value)

from PyQt6 import QtWidgets

import qualcoder
from qualcoder.add_item_name import DialogAddItemName


def qt_base_constructor_calls(init_function):
    """ Lines of the calls that build the Qt object inside an __init__: super().__init__(...) and
    explicit calls such as QtWidgets.QDialog.__init__(self). """

    lines = []
    for node in ast.walk(init_function):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "__init__"):
            continue
        target = node.func.value
        if isinstance(target, ast.Call) and getattr(target.func, "id", "") == "super":
            lines.append(node.lineno)
        elif isinstance(target, ast.Attribute) and target.attr.startswith("Q"):
            lines.append(node.lineno)
        elif isinstance(target, ast.Name) and target.id.startswith("Q"):
            lines.append(node.lineno)
    return sorted(lines)


def classes_building_the_qt_object_twice(package_directory):
    """ (file name, class name, lines) of the classes derived from a Qt class whose __init__ calls the
    base constructor more than once. Generated GUI modules are skipped. """

    found = []
    for path in sorted(Path(package_directory).rglob("*.py")):
        if "GUI" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        for class_ in (node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)):
            base_names = [getattr(base, "attr", getattr(base, "id", "")) for base in class_.bases]
            if not any(name.startswith("Q") for name in base_names):
                continue
            for function in class_.body:
                if isinstance(function, ast.FunctionDef) and function.name == "__init__":
                    lines = qt_base_constructor_calls(function)
                    if len(lines) > 1:
                        found.append((path.name, class_.name, lines))
    return found


class TestQtBaseConstructor(TestCase):

    def test_no_class_calls_the_qt_base_constructor_twice(self):
        found = classes_building_the_qt_object_twice(Path(qualcoder.__file__).parent)
        self.assertEqual([], found)


class TestNameDialog(TestCase):

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.qt_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self.app = SimpleNamespace(settings={'fontsize': 10})

    def test_name_dialog_is_one_qt_dialog(self):
        dialog = DialogAddItemName(self.app, [{'name': 'Code'}], "Rename code", "Code name")
        same_dialog = [widget for widget in QtWidgets.QApplication.topLevelWidgets() if widget is dialog]
        self.assertEqual(1, len(same_dialog))
