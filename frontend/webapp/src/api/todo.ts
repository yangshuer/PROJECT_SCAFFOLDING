import client from './client'

export interface Todo {
  id: string
  user_id: string
  title: string
  done: boolean
  created_at: string
  updated_at: string
}

export async function listTodos(): Promise<Todo[]> {
  const { data } = await client.get('/api/demo/todos')
  return data
}

export async function createTodo(title: string): Promise<Todo> {
  const { data } = await client.post('/api/demo/todos', { title })
  return data
}

export async function updateTodo(id: string, payload: { title?: string; done?: boolean }): Promise<Todo> {
  const { data } = await client.put(`/api/demo/todos/${id}`, payload)
  return data
}

export async function deleteTodo(id: string): Promise<void> {
  await client.delete(`/api/demo/todos/${id}`)
}
