"""Sentiment engine: lexicon baseline with negation and sarcasm handling.

Returns a label (negative, neutral, positive) and a confidence score.
This baseline must reach 80% agreement with the team-labelled validation
set; if it does not, it is replaced by a trained model behind the same
score() interface.
"""
import re  # Regular expressions split the text into words

POSITIVE = {  # Words that add +1 to the score
    # General praise and speed words
    "good", "great", "clean", "friendly", "helpful", "fast", "quick", "love",
    # Comfort, reliability and thanks
    "nice", "smooth", "easy", "reliable", "comfortable", "thanks", "thank",
    # Safety, courtesy and improvement words
    "safe", "polite", "improved", "awesome", "excellent", "punctual", "accessible",
}  # End of the positive word set
NEGATIVE = {  # Words that add -1 to the score
    # Delays, dirt, rudeness, safety and breakdowns
    "late", "delayed", "delay", "dirty", "filthy", "rude", "unsafe", "broken",
    # Cancellations, crowding and strong negative words
    "cancelled", "canceled", "slow", "crowded", "packed", "terrible", "awful",
    # Being stuck, smells, missed trips, unreliability, app crashes
    "worst", "stuck", "smells", "missed", "unreliable", "crashes", "crash",
    # Cost, fear, ghost buses (shown but never came) and cold
    "expensive", "scary", "useless", "garbage", "ghost", "freezing", "bad",
}  # End of the negative word set
# Words that flip the polarity of the word after them
NEGATORS = {"not", "no", "never", "isn't", "wasn't", "don't", "didn't", "aren't"}
# Positive words that cancel out against a service failure usually signal
# sarcasm: "Thanks LRT for being late again" is a complaint, not praise.
# Service failure words used by the sarcasm rule below
FAILURE_CUES = {"late", "delayed", "cancelled", "canceled", "stuck", "broken", "ghost"}

TOKEN = re.compile(r"[a-z][a-z'-]*")  # A word: a letter, then letters, apostrophes or hyphens


def score(text):  # Return (label, confidence) for one feedback text
    tokens = TOKEN.findall(text.lower())  # Lower-case the text and split it into words
    total = 0  # Running score: +1 per positive word, -1 per negative word
    pos_hits = 0  # Positive words seen, used to detect sarcasm
    for i, tok in enumerate(tokens):  # Walk through the words with their positions
        # +1 for a positive word, -1 for a negative one, 0 otherwise
        polarity = 1 if tok in POSITIVE else -1 if tok in NEGATIVE else 0
        if polarity == 0:  # Words in neither list do not count
            continue  # Go to the next word
        # A negator in the two words before this one ("not very good")
        if any(t in NEGATORS for t in tokens[max(0, i - 2):i]):
            polarity = -polarity  # Flip the sign: "not good" is negative, "not late" is positive
        if polarity > 0:  # Count positive words after negation is applied
            pos_hits += 1  # One more positive word
        total += polarity  # Add this word's polarity to the running score

    # Praise that exactly cancels out next to a failure word is sarcasm
    sarcastic = total == 0 and pos_hits > 0 and bool(FAILURE_CUES & set(tokens))
    if sarcastic:  # Sarcastic praise is really a complaint
        total = -1  # Score the sarcastic praise as mildly negative

    if total > 0:  # More positive than negative words
        label = "positive"  # Positive overall
    elif total < 0:  # More negative than positive words
        label = "negative"  # Negative overall
    else:  # Balanced, or no sentiment words at all
        label = "neutral"  # Neutral overall
    # 0.5 when neutral, else 0.55 + 0.15 per point, capped at 0.95
    confidence = 0.5 if total == 0 else min(0.95, 0.55 + 0.15 * abs(total))
    return label, round(confidence, 2)  # Label plus confidence rounded to two decimals
