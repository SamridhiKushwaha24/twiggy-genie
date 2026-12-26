import os
# Tests answer the second question instantly; a dedicated test restores the real delay.
os.environ.setdefault("HIGH_VALUE_MIN_DELAY_SECONDS", "0")
