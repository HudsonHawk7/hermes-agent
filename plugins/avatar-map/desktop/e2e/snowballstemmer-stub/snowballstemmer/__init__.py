"""Minimal snowballstemmer so the 3.11 e2e venv can import tools.tool_search_catalog.

Do not pip-install snowballstemmer into the live Hermes venv. pyproject only pins
that package on 3.14+. Put this directory on PYTHONPATH for the eval sandbox.
"""


class _Stemmer:
    def stemWord(self, word):
        return word

    def stemWords(self, words):
        return list(words)


def stemmer(language="english"):
    return _Stemmer()
