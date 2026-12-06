"""Minimal S-expression parser/writer for KiCad files."""
import re


class Sym(str):
    """Unquoted atom."""
    pass


_tok = re.compile(r'\s*(?:(\()|(\))|"((?:[^"\\]|\\.)*)"|([^\s()"]+))', re.S)
_unesc = re.compile(r'\\(.)', re.S)


def _unescape(s):
    return _unesc.sub(lambda m: {'n': '\n', 't': '\t'}.get(m.group(1), m.group(1)), s)


def parse(text):
    stack = [[]]
    pos = 0
    n = len(text)
    while pos < n:
        m = _tok.match(text, pos)
        if not m:
            if text[pos:].strip() == '':
                break
            raise ValueError("parse error at %d: %r" % (pos, text[pos:pos + 40]))
        pos = m.end()
        if m.group(1):
            stack.append([])
        elif m.group(2):
            lst = stack.pop()
            stack[-1].append(lst)
        elif m.group(3) is not None:
            stack[-1].append(_unescape(m.group(3)))
        else:
            stack[-1].append(Sym(m.group(4)))
    return stack[0]


def q(s):
    s = str(s).replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n')
    return '"' + s + '"'


def dumps(e, indent=0):
    if isinstance(e, list):
        if not e:
            return "()"
        simple = all(not isinstance(x, list) for x in e)
        if simple:
            return "(" + " ".join(dumps(x) for x in e) + ")"
        out = "(" + dumps(e[0])
        i = 1
        while i < len(e) and not isinstance(e[i], list):
            out += " " + dumps(e[i])
            i += 1
        for x in e[i:]:
            out += "\n" + "\t" * (indent + 1) + dumps(x, indent + 1)
        out += "\n" + "\t" * indent + ")"
        return out
    if isinstance(e, Sym):
        return str(e)
    if isinstance(e, bool):
        return "yes" if e else "no"
    if isinstance(e, int):
        return str(e)
    if isinstance(e, float):
        s = ("%.4f" % e).rstrip('0').rstrip('.')
        return '0' if s in ('-0', '') else s
    return q(e)


def find(e, key):
    return [x for x in e if isinstance(x, list) and x and x[0] == key]


def find1(e, key):
    r = find(e, key)
    return r[0] if r else None
