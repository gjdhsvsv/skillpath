"""Repeatable cost projections for the invitation-only course pilot."""

from decimal import Decimal


PRICES_CHECKED_ON = '2026-11-20'
DEEPSEEK_PRICES_URL = 'https://api-docs.deepseek.com/zh-cn/quick_start/pricing/'
HOST_PRICES_URL = 'https://cloud.tencent.com/document/product/1207/73452/'
HOST_LIST_PRICE = Decimal('35.00')  # CNY/month, mainland Lighthouse 2 vCPU / 2 GB / 40 GB SSD
DAILY_MODEL_BUDGET = Decimal('5.00')
MAX_CALL_RESERVE = Decimal('0.10')

MILLION = Decimal(1_000_000)
# CNY per million tokens: cache-hit input, cache-miss input, output.
PEAK_RATES = (Decimal('0.04'), Decimal('2'), Decimal('8'))
OFF_PEAK_RATES = (Decimal('0.02'), Decimal('1'), Decimal('4'))
TYPICAL_TOKENS = (6_000, 3_000)
MAX_TOKENS = (12_000, 8_000)
PILOT_LOADS = ((5, 1), (5, 3), (20, 1), (20, 3))


def flash_text_cost(input_tokens: int, output_tokens: int, *, cached_input_tokens: int = 0, peak: bool = True):
    """Project a text-only Flash request at the checked rates."""
    if not 0 <= cached_input_tokens <= input_tokens or output_tokens < 0:
        raise ValueError('Token counts must be nonnegative and cache hits cannot exceed input.')
    hit_price, miss_price, output_price = PEAK_RATES if peak else OFF_PEAK_RATES
    uncached_input_tokens = input_tokens - cached_input_tokens
    return (
        cached_input_tokens * hit_price
        + uncached_input_tokens * miss_price
        + output_tokens * output_price
    ) / MILLION


def daily_scenarios():
    """Yield users, billable calls per user, total calls and two peak costs."""
    typical_cost = flash_text_cost(*TYPICAL_TOKENS)
    max_cost = flash_text_cost(*MAX_TOKENS)
    for users, calls_per_user in PILOT_LOADS:
        total_calls = users * calls_per_user
        yield users, calls_per_user, total_calls, typical_cost * total_calls, max_cost * total_calls


def calls_after_sequential_settlement(charge: Decimal):
    """Capacity for a constant positive charge no greater than the reservation."""
    if not 0 < charge <= MAX_CALL_RESERVE:
        raise ValueError('The settled charge must be positive and within the reservation.')
    # Reserve the full cap before each request, then record the settled charge.
    return int((DAILY_MODEL_BUDGET - MAX_CALL_RESERVE) // charge) + 1
