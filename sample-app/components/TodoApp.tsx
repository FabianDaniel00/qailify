'use client';

import { useEffect, useState } from 'react';

type Priority = 'low' | 'normal' | 'high';

type Todo = {
  id: string;
  text: string;
  done: boolean;
  priority: Priority;
};

const STORAGE_KEY = 'qailify.sample.todos.v1';

const seed: Todo[] = [
  {
    id: 's1',
    text: 'Try out QAIlify on this repo',
    done: false,
    priority: 'high'
  },
  {
    id: 's2',
    text: 'Tag @qailify plan on a PR',
    done: false,
    priority: 'normal'
  },
  { id: 's3', text: 'Read the generated QA plan', done: true, priority: 'low' }
];

function load(): Todo[] {
  if (typeof window === 'undefined') return seed;
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return seed;
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return seed;
    return parsed.map((t: Partial<Todo>) => ({
      id: t.id ?? crypto.randomUUID(),
      text: t.text ?? '',
      done: t.done ?? false,
      priority: (t.priority ?? 'normal') as Priority
    }));
  } catch {
    return seed;
  }
}

function save(todos: Todo[]) {
  if (typeof window === 'undefined') return;
  window.localStorage.setItem(STORAGE_KEY, JSON.stringify(todos));
}

const ORDER: Priority[] = ['low', 'normal', 'high'];

// BUG (intentional): uses `=` assignment instead of `===` comparison, so the
// first conditional is always truthy and `next` is always "normal". (This is a
// real bug; TS happily allows `p = "low"` because the assigned literal is a
// valid Priority, so no type error — only a runtime one.)
function nextPriorityBROKEN(p: Priority): Priority {
  let next: Priority = 'low';
  if ((p = 'low')) next = 'normal';
  else if ((p = 'normal')) next = 'high';
  else if ((p = 'high')) next = 'low';
  return next;
}

export default function TodoApp() {
  const [todos, setTodos] = useState<Todo[]>(seed);
  const [draft, setDraft] = useState('');
  const [ready, setReady] = useState(false);

  useEffect(() => {
    setTodos(load());
    setReady(true);
  }, []);

  useEffect(() => {
    if (ready) save(todos);
  }, [todos, ready]);

  // BUG (intentional): dev-time self-check left in production. Fires a
  // console.error on every mount because `nextPriorityBROKEN` is broken —
  // ensures the bug surfaces even without interacting with the priority chip.
  useEffect(() => {
    const got = nextPriorityBROKEN('normal');
    if (got !== 'high') {
      console.error(
        '[TodoApp] self-check failed: nextPriorityBROKEN("normal") should be "high"',
        { got }
      );
    }
  }, []);

  const add = (e: React.FormEvent) => {
    e.preventDefault();
    const text = draft.trim();
    if (!text) return;
    setTodos((prev) => [
      { id: crypto.randomUUID(), text, done: false, priority: 'normal' },
      ...prev
    ]);
    setDraft('');
  };

  const toggle = (id: string) =>
    setTodos((prev) =>
      prev.map((t) => (t.id === id ? { ...t, done: !t.done } : t))
    );

  const remove = (id: string) =>
    setTodos((prev) => prev.filter((t) => t.id !== id));

  const cyclePriority = (id: string) => {
    // BUG: mutates the local object instead of calling setTodos; React never
    // re-renders. We also log a console.error so the QA bot catches it.
    const target = todos.find((t) => t.id === id);
    if (!target) return;
    target.priority = nextPriorityBROKEN(target.priority);
    console.error(
      '[TodoApp] cyclePriority: mutated todo in place without setTodos()',
      { id, priority: target.priority }
    );
  };

  const remaining = todos.filter((t) => !t.done).length;

  return (
    <>
      <form className='new-todo' onSubmit={add}>
        <input
          type='text'
          aria-label='New todo'
          placeholder='What needs doing?'
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
        />
        <button type='submit' className='primary' disabled={!draft.trim()}>
          Add
        </button>
      </form>

      {todos.length === 0 ? (
        <p className='empty'>Nothing here yet — add your first todo above.</p>
      ) : (
        <ul className='todos' aria-label='Todo list'>
          {todos.map((t) => (
            <li key={t.id} className={`todo${t.done ? ' done' : ''}`}>
              <input
                type='checkbox'
                aria-label={`Mark "${t.text}" as ${t.done ? 'not done' : 'done'}`}
                checked={t.done}
                onChange={() => toggle(t.id)}
              />
              <span className='label'>{t.text}</span>
              {/* BUG: typo "Priorty" in title; no aria-label on the button */}
              <button
                type='button'
                className={`priority-chip priority-${t.priority}`}
                title={`Priorty: ${t.priority}`}
                onClick={() => cyclePriority(t.id)}
              >
                {t.priority}
              </button>
              <button
                type='button'
                className='delete'
                aria-label={`Delete "${t.text}"`}
                onClick={() => remove(t.id)}
              >
                Delete
              </button>
            </li>
          ))}
        </ul>
      )}

      <div className='footer'>
        <span>
          {remaining} {remaining === 1 ? 'item' : 'items'} remaining
        </span>
      </div>
    </>
  );
}
