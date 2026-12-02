"""LangGraph 1.2.25 with SqliteSaver: 5 sequential nodes, each 10 chunks of 0.2 s work. Logs every chunk run."""
import sys, time, sqlite3
from typing import TypedDict
from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.sqlite import SqliteSaver
db, mode, log = sys.argv[1], sys.argv[2], sys.argv[3]
class S(TypedDict):
    done: list
def make(k):
    def node(s: S):
        for j in range(10):
            time.sleep(0.2)
            with open(log, 'a') as f: f.write(f'{mode} n{k} c{j}\n')
        return {'done': s['done'] + [k]}
    return node
g = StateGraph(S)
for k in range(1, 6): g.add_node(f'n{k}', make(k))
g.add_edge(START, 'n1')
for k in range(1, 5): g.add_edge(f'n{k}', f'n{k+1}')
g.add_edge('n5', END)
app = g.compile(checkpointer=SqliteSaver(sqlite3.connect(db, check_same_thread=False)))
cfg = {'configurable': {'thread_id': 't1'}}
print(app.invoke({'done': []} if mode == 'start' else None, cfg, durability='sync'))
