"""
script_generator.py — AMB ENTERPRISE Pipeline
Groq API load balancer with round-robin key rotation.
Generates a 5,000+ word horror story chapter-by-chapter.
"""

import time
import json
from typing import Callable, List, Dict, Optional

try:
    import groq as groq_lib
except ImportError:
    groq_lib = None  # Will be caught at runtime


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """You are a master horror storyteller. You write in the style of 
Stephen King and Lovecraft — atmospheric, deeply immersive, psychologically unsettling.
Your stories feature vivid sensory details, dread-building pacing, and shocking revelations.
Always write in first-person or close third-person perspective.
Never break character. Never add commentary outside the story.
Write each chapter as a seamless continuation of the previous content."""

CHAPTER_PROMPT_TEMPLATE = """Continue the horror story titled "{title}".

This is Chapter {chapter_num}.

Previous story context (last portion):
---
{context}
---

Write a full chapter of at least 700 words. The chapter must:
- Begin immediately where the previous chapter ended
- Deepen the horror and mystery
- Include rich atmospheric descriptions
- End on a cliffhanger or moment of dread

Write only the chapter text, no titles or headings."""

OPENING_PROMPT_TEMPLATE = """Write the opening chapter of a horror story titled "{title}".

This is Chapter 1.

Write a full opening chapter of at least 700 words. The chapter must:
- Establish the protagonist and their ordinary world
- Introduce a subtle but deeply unsettling anomaly
- Use rich, atmospheric prose
- End with the first true moment of terror

Write only the chapter text, no titles or headings."""

METADATA_PROMPT_TEMPLATE = """Based on the following horror story, generate metadata for a YouTube video.
Response MUST be in raw JSON format matching this JSON schema:
{{
  "title": "A highly engaging, click-worthy, suspenseful YouTube Video Title",
  "description": "A 5-6 line YouTube video description that summarizes the horror story, includes a call-to-action, and ends with 5 relevant hashtags"
}}

Story:
---
{story_text}
---

Return ONLY the raw JSON object, no markdown code blocks, no introductory or concluding text."""


# ---------------------------------------------------------------------------
# Load Balancer
# ---------------------------------------------------------------------------

class GroqLoadBalancer:
    """
    Round-robin Groq API key rotator.
    Cycles through 3 keys to distribute requests and bypass per-key rate limits.
    """

    def __init__(self, api_keys: List[str]):
        if not api_keys or len(api_keys) == 0:
            raise ValueError("At least one Groq API key is required.")
        # Filter out empty strings
        self.api_keys = [k for k in api_keys if k.strip()]
        if not self.api_keys:
            raise ValueError("All provided Groq API keys are empty.")
        self._index = 0

    def _get_next_key(self) -> str:
        """Get next API key in round-robin order."""
        key = self.api_keys[self._index % len(self.api_keys)]
        self._index += 1
        return key

    def _get_client(self) -> "groq_lib.Groq":
        """Build a Groq client with the next available key."""
        if groq_lib is None:
            raise RuntimeError("groq package is not installed. Run dependencies.py first.")
        return groq_lib.Groq(api_key=self._get_next_key())

    def complete(
        self,
        messages: List[Dict[str, str]],
        model: str = "llama-3.3-70b-versatile",
        max_tokens: int = 2048,
        retries: int = 3,
        log: Optional[Callable[[str], None]] = None,
    ) -> str:
        """
        Send a chat completion request, rotating keys on rate limit errors.

        Args:
            messages:   List of {role, content} dicts.
            model:      Groq model identifier.
            max_tokens: Max tokens for the response.
            retries:    Number of key rotations to attempt before raising.
            log:        Optional logging callback.

        Returns:
            The assistant's response text.
        """
        if log is None:
            log = print

        last_error = None
        for attempt in range(retries):
            client = self._get_client()
            try:
                response = client.chat.completions.create(
                    model=model,
                    messages=messages,
                    max_tokens=max_tokens,
                    temperature=0.9,
                )
                return response.choices[0].message.content.strip()

            except Exception as e:
                error_str = str(e).lower()
                if "rate" in error_str or "limit" in error_str or "429" in error_str:
                    log(f"[GROQ] Rate limit hit on key slot {(self._index - 1) % len(self.api_keys)}. "
                        f"Rotating key (attempt {attempt + 1}/{retries})...")
                    time.sleep(2)
                    last_error = e
                else:
                    log(f"[GROQ] API error: {e}")
                    raise

        raise RuntimeError(f"All Groq key rotations exhausted after {retries} attempts. Last error: {last_error}")


# ---------------------------------------------------------------------------
# Story Generator
# ---------------------------------------------------------------------------

class StoryGenerator:
    """
    Generates a multi-chapter horror story using the Groq load balancer.
    Targets 5,000+ words across all chapters.
    """

    TARGET_WORDS = 5000
    MAX_CHAPTERS = 10
    CONTEXT_WINDOW_CHARS = 1500  # Characters of previous text sent as context

    def __init__(self, api_keys: List[str]):
        self.balancer = GroqLoadBalancer(api_keys)

    def _count_words(self, text: str) -> int:
        return len(text.split())

    def generate_full_script(
        self,
        title: str,
        log: Optional[Callable[[str], None]] = None,
    ) -> Dict:
        """
        Generate a complete horror story with 5,000+ words.

        Args:
            title: The story title / video title.
            log:   Optional logging callback.

        Returns:
            {
                "title": str,
                "chapters": [str, ...],
                "full_text": str,
                "word_count": int,
            }
        """
        if log is None:
            log = print

        log(f"[SCRIPT] Starting story generation: '{title}'")
        chapters = []
        full_text = ""
        chapter_num = 1

        while self._count_words(full_text) < self.TARGET_WORDS and chapter_num <= self.MAX_CHAPTERS:
            log(f"[SCRIPT] Generating Chapter {chapter_num} "
                f"(current word count: {self._count_words(full_text)}/{self.TARGET_WORDS})...")

            # Build context from the last N characters of accumulated story
            context = full_text[-self.CONTEXT_WINDOW_CHARS:] if full_text else ""

            # Select prompt
            if chapter_num == 1:
                user_prompt = OPENING_PROMPT_TEMPLATE.format(title=title)
            else:
                user_prompt = CHAPTER_PROMPT_TEMPLATE.format(
                    title=title,
                    chapter_num=chapter_num,
                    context=context,
                )

            messages = [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user",   "content": user_prompt},
            ]

            chapter_text = self.balancer.complete(
                messages=messages,
                max_tokens=2048,
                log=log,
            )

            chapters.append(chapter_text)
            full_text += ("\n\n" if full_text else "") + chapter_text
            log(f"[SCRIPT] Chapter {chapter_num} done — "
                f"added {self._count_words(chapter_text)} words.")
            chapter_num += 1

        total_words = self._count_words(full_text)
        log(f"[SCRIPT] Story complete: {total_words} words across {len(chapters)} chapters.")

        # Generate YouTube Video Metadata
        log("[SCRIPT] Generating YouTube video metadata (Title, Description, Hashtags)...")
        metadata_messages = [
            {
                "role": "system",
                "content": "You are a YouTube SEO and digital marketing expert specialized in viral horror content. You always reply in raw JSON format matching the requested schema.",
            },
            {
                "role": "user",
                "content": METADATA_PROMPT_TEMPLATE.format(story_text=full_text[:6000]),
            },
        ]

        yt_title = title
        yt_description = (
            f"Horror story: {title}\nWatch this terrifying horror story unfold..."
        )

        try:
            metadata_response = self.balancer.complete(
                messages=metadata_messages,
                max_tokens=512,
                log=log,
            )
            cleaned_res = metadata_response.strip()
            if cleaned_res.startswith("```"):
                lines = cleaned_res.split("\n")
                if lines[0].startswith("```"):
                    lines = lines[1:]
                if lines[-1].strip() == "```":
                    lines = lines[:-1]
                cleaned_res = "\n".join(lines).strip()

            meta_data = json.loads(cleaned_res)
            yt_title = meta_data.get("title", title)
            yt_description = meta_data.get("description", yt_description)
            log(f"[SCRIPT] Metadata generated successfully. Title: '{yt_title}'")
        except Exception as e:
            log(f"[SCRIPT] WARNING: Failed to generate metadata JSON: {e}. Using fallback values.")

        return {
            "title": title,
            "chapters": chapters,
            "full_text": full_text,
            "word_count": total_words,
            "yt_title": yt_title,
            "yt_description": yt_description,
        }


# ---------------------------------------------------------------------------
# Convenience wrapper
# ---------------------------------------------------------------------------

def generate_full_script(
    title: str,
    api_keys: List[str],
    log: Optional[Callable[[str], None]] = None,
) -> Dict:
    """Module-level convenience function."""
    gen = StoryGenerator(api_keys)
    return gen.generate_full_script(title=title, log=log)


if __name__ == "__main__":
    import json
    import os

    settings_path = os.path.join(os.path.dirname(__file__), "config", "settings.json")
    with open(settings_path) as f:
        cfg = json.load(f)

    result = generate_full_script(
        title="The House That Whispers Back",
        api_keys=cfg["groq_api_keys"],
    )
    print(f"\nTotal words: {result['word_count']}")
    print(result["full_text"][:500])
