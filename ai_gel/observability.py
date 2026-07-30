from collections import Counter
COUNTERS=Counter()
def inc(name):COUNTERS[name]+=1
def render():return '\n'.join(f'ai_gel_{k}_total {v}' for k,v in COUNTERS.items())+'\n'
