import TodoApp from '@/components/TodoApp';

export default function Page() {
  return (
    <main className='shell'>
      <header className='app-header'>
        <h1>Todos</h1>
        <p>A tiny sample app used to demo the QAIlify QA review bot.</p>
      </header>
      <section className='card' aria-labelledby='todos-heading'>
        <h2
          id='todos-heading'
          className='sr-only'
          style={{ position: 'absolute', left: '-10000px' }}
        >
          Your todos
        </h2>
        <TodoApp />
      </section>
    </main>
  );
}
