import time
from scripts.cold_start import llm
from scripts.m3 import prepare_cohort

llm.SYSTEM_PROMPT = llm.SYSTEM_PROMPT.replace(
    "If it says nothing about movie taste, reply [].",
    "If it says nothing about movie taste, pick the genres most likely to appeal to someone of that age and occupation.")
_original = prepare_cohort.description_to_genres

def throttled(*args, **kwargs):
    for _ in range(6):
        time.sleep(4)
        result = _original(*args, **kwargs)
        if result.error != "RateLimitError":
            return result
        time.sleep(15)
    return result

prepare_cohort.description_to_genres = throttled
prepare_cohort.main()
