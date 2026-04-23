'use client';

import { useEffect, useState } from 'react';

type Todo = {
  id: string;
  text: string;
  done: boolean;
};

const STORAGE_KEY = 'qailify.sample.todos.v1';

const seed: Todo[] = [
  { id: 's1', text: 'Try out QAIlify on this repo', done: false },
  { id: 's2', text: 'Tag @qailify plan on a PR', done: false },
  { id: 's3', text: 'Read the generated QA plan', done: true }
];

function load(): Todo[] {
  if (typeof window === 'undefined') return seed;
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return seed;
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return seed;
    return parsed;
  } catch {
    return seed;
  }
}

function save(todos: Todo[]) {
  if (typeof window === 'undefined') return;
  window.localStorage.setItem(STORAGE_KEY, JSON.stringify(todos));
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

  const add = (e: React.FormEvent) => {
    e.preventDefault();
    const text = draft.trim();
    if (!text) return;
    setTodos((prev) => [
      { id: crypto.randomUUID(), text, done: false },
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

  const clearCompleted = () => setTodos((prev) => prev.filter((t) => !t.done));

  const remaining = todos.filter((t) => !t.done).length;
  const completedCount = todos.length - remaining;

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
        {completedCount > 0 && (
          <button
            type='button'
            className='clear-completed'
            onClick={clearCompleted}
          >
            Clear completed ({completedCount})
          </button>
        )}
      </div>
    </>
  );
}
