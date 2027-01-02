#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 MOD Audio Limited
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Rules of CONTRIBUTING.md ("Webserver rules") that can be checked by reading the code. Needs no tornado.

Run with:  python3 -m unittest discover -s test -p 'test_*.py'
"""

import ast
import os
import unittest
import warnings

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SHELL_CALLS = ("system", "popen", "getoutput", "getstatusoutput")

# Shell commands with a variable part that were reviewed. Do not add to this list: use a list of arguments.
REVIEWED_SHELL = {
    ("mod/profile.py", "apply_mixer_values"),  # numbers, and names from a fixed list
    ("mod/profile.py", "set_configurable_input_mode"),   # checked against a fixed list first, like the next two
    ("mod/profile.py", "set_configurable_output_mode"),
    ("mod/profile.py", "set_exp_mode"),
    ("mod/webserver.py", "process_file"),      # a file name we made up (uuid4)
}


def parse(path):
    with open(os.path.join(REPO_ROOT, path), encoding="utf-8") as fh:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return ast.parse(fh.read(), path)


def python_files():
    for folder in ("mod", "modtools"):
        for root, dirs, files in os.walk(os.path.join(REPO_ROOT, folder)):
            dirs[:] = [d for d in dirs if d not in ("old", "__pycache__")]
            for name in files:
                if name.endswith(".py"):
                    yield os.path.relpath(os.path.join(root, name), REPO_ROOT)


def is_constant(node):
    return isinstance(node, ast.Constant) or type(node).__name__ == "Str"


def shell_commands_with_variables(tree):
    "[(function name, line)]"
    found = []
    def visit(node, function):
        if isinstance(node, ast.FunctionDef):
            function = node.name
        if isinstance(node, ast.Call):
            name  = getattr(node.func, "attr", getattr(node.func, "id", None))
            owner = getattr(getattr(node.func, "value", None), "id", None)
            shell = (name in SHELL_CALLS and owner != "platform") or any(k.arg == "shell" and getattr(k.value, "value", True) for k in node.keywords)
            if shell and not (node.args and is_constant(node.args[0])):
                found.append((function, node.lineno))
        for child in ast.iter_child_nodes(node):
            visit(child, function)
    visit(tree, None)
    return found


def members(tree, classname):
    "names defined in a class: methods, class attributes, and anything set on self"
    names = set()
    for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == classname):
        for node in ast.walk(cls):
            if isinstance(node, ast.FunctionDef):
                names.add(node.name)
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                names.add(node.id)
            elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store) and getattr(node.value, "id", None) == "self":
                names.add(node.attr)
    return names


def missing_members(tree, host, session):
    "uses of SESSION.x and SESSION.host.x (self.host.x in session.py) where x does not exist"
    missing = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        owner = node.value
        if isinstance(owner, ast.Attribute) and owner.attr == "host" and getattr(owner.value, "id", None) in ("SESSION", "self"):
            if node.attr not in host:
                missing.append("host.%s (line %i)" % (node.attr, node.lineno))
        elif getattr(owner, "id", None) == "SESSION" and node.attr not in session:
            missing.append("SESSION.%s (line %i)" % (node.attr, node.lineno))
    return missing


class CodeRulesTest(unittest.TestCase):
    def test_no_shell_command_with_a_variable(self):
        for path in python_files():
            for function, line in shell_commands_with_variables(parse(path)):
                self.assertIn((path.replace(os.sep, "/"), function), REVIEWED_SHELL,
                              "%s:%i builds a shell command, use a list of arguments" % (path, line))

    def test_everything_used_from_host_and_session_exists(self):
        "a method removed from Host as unused was still called by the webserver on the release branch (2026-10)"
        host    = members(parse("mod/host.py"), "Host")
        session = members(parse("mod/session.py"), "Session")
        for path in ("mod/webserver.py", "mod/session.py"):
            self.assertEqual(missing_members(parse(path), host, session), [], path)

    def test_the_checks_find_what_they_look_for(self):
        self.assertEqual(shell_commands_with_variables(ast.parse("def f(x):\n  os.system('a %s' % x)")), [("f", 2)])
        self.assertEqual(shell_commands_with_variables(ast.parse("subprocess.Popen(x, shell=True)")), [(None, 1)])
        self.assertEqual(shell_commands_with_variables(ast.parse("os.system('sync')\nsubprocess.Popen(['a', x])")), [])
        self.assertEqual(missing_members(ast.parse("SESSION.host.a()\nSESSION.host.b()\nSESSION.c()"), {"a"}, {"host"}),
                         ["host.b (line 2)", "SESSION.c (line 3)"])


if __name__ == "__main__":
    unittest.main()
