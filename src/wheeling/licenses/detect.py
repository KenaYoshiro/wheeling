"""Which licence a LICENSE file holds, from its text.

GitHub and GitLab identify licence files themselves; Codeberg's API doesn't, and GitLab gives up on
some ("other"). This recognises the licences most projects use from the phrases their texts can't
do without. It answers only when sure: anything else is None, and the licence stays unknown.
"""

from __future__ import annotations

import re

LICENSE_FILE = re.compile(r"^(licen[cs]e|copying)([-._][\w.-]*)?$", re.I)
NOTICE_FILE = re.compile(r"^notice([-._][\w.-]*)?$", re.I)
HEAD = 1200   # the title of a full licence text comes within its first lines

# (SPDX id, [title, other phrases]) that must all appear in the title area. Texts name other
# licences (the LGPL builds on the GPL, the GPL mentions the AGPL): the title that comes first wins.
_TITLED = [
    ("AGPL-3.0", ["gnu affero general public license", "version 3"]),
    ("LGPL-3.0", ["gnu lesser general public license", "version 3"]),
    ("LGPL-2.1", ["gnu lesser general public license", "version 2.1"]),
    ("LGPL-2.0", ["gnu library general public license", "version 2"]),
    ("GPL-3.0", ["gnu general public license", "version 3"]),
    ("GPL-2.0", ["gnu general public license", "version 2"]),
    ("MPL-2.0", ["mozilla public license", "2.0"]),
    ("Apache-2.0", ["apache license", "version 2.0"]),
    ("EPL-2.0", ["eclipse public license", "v 2.0"]),
    ("EPL-1.0", ["eclipse public license", "v 1.0"]),
    ("EUPL-1.2", ["european union public licen", "1.2"]),
    ("BSL-1.0", ["boost software license", "version 1.0"]),
    ("CC0-1.0", ["cc0 1.0 universal"]),
    ("WTFPL", ["do what the fuck you want to public license"]),
]
# Permissive licences are short and usually start with a copyright line: match their wording anywhere.
_WORDED = [
    ("Unlicense", ["this is free and unencumbered software released into the public domain"]),
    ("X11", ["permission is hereby granted, free of charge, to any person obtaining a copy", "x consortium"]),
    ("MIT", ["permission is hereby granted, free of charge, to any person obtaining a copy",
             "the above copyright notice and this permission notice shall be included"]),
    ("ISC", ["for any purpose with or without fee is hereby granted",
             "the above copyright notice and this permission notice appear in all copies"]),
    ("0BSD", ["for any purpose with or without fee is hereby granted"]),
    ("BSD-4-Clause", ["redistribution and use in source and binary forms", "all advertising materials mentioning"]),
    ("BSD-3-Clause-Clear", ["redistribution and use in source and binary forms",
                            "no express or implied licenses to any party's patent rights are granted"]),
    ("BSD-3-Clause", ["redistribution and use in source and binary forms", "neither the name of"]),
    ("BSD-3-Clause", ["redistribution and use in source and binary forms", "may not be used to endorse"]),
    ("BSD-2-Clause", ["redistribution and use in source and binary forms",
                      "redistributions in binary form must reproduce"]),
    ("Zlib", ["provided 'as-is', without any express or implied warranty",
              "altered source versions must be plainly marked"]),
]


def _normal(text: str) -> str:
    text = text.lower().replace("’", "'").replace("`", "'")
    return re.sub(r"[\s*#/]+", " ", text)   # line breaks and comment markers out


def identify(text: str | None) -> str | None:
    """The SPDX id of the licence a file holds, or None when it isn't recognised."""
    if not text or not text.strip():
        return None
    words = _normal(text)
    head = words[:HEAD]
    titled = [(head.index(phrases[0]), spdx) for spdx, phrases in _TITLED if all(p in head for p in phrases)]
    if titled:
        return min(titled, key=lambda t: t[0])[1]   # min keeps the earlier entry on a tie
    for spdx, phrases in _WORDED:
        if all(p in words for p in phrases):
            return spdx
    return None
