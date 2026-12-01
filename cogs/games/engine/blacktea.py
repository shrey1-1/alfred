# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
import pathlib
import random
from typing import Tuple


class BlackTea:
    """
    BlackTea Game Logic
    """

    def __init__(
        self,
        prompt_len: int = 3,
    ) -> None:
        parent = pathlib.Path(__file__).parent
        with open(parent / "assets/words.txt", "r", encoding="utf-8") as f:
            self._valid_words = set(f.read().splitlines())

        self._prompt_len = max(2, prompt_len)
        self._prompt_pool = [w for w in self._valid_words if len(w) >= self._prompt_len]
        self.used_words: set[str] = set()

    def get_prompt(self) -> str:
        word = random.choice(self._prompt_pool)
        start = random.randint(0, len(word) - self._prompt_len)
        return word[start : start + self._prompt_len].upper()

    def is_valid_guess(self, guess: str, prompt: str) -> Tuple[bool, str]:
        guess_lower = guess.lower()
        prompt_lower = prompt.lower()

        if prompt_lower not in guess_lower:
            return False, f"Doesn't contain `{prompt.upper()}`."
        if guess_lower in self.used_words:
            return False, "Word was already used!"
        if guess_lower not in self._valid_words:
            return False, "Not a valid dictionary word."

        self.used_words.add(guess_lower)
        return True, "Valid"
