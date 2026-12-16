import pg from 'pg'
import assert from 'node:assert/strict'

const mode = process.argv[2]
const pool = new pg.Pool({ max: 1 })
if (mode === 'leak') {
  pool.on('connect', client => {
    client.setup = client.query("SET statement_timeout = '2s'")
  })
}
const app = await pool.connect()
await app.setup
const neighbour = new pg.Client()
await neighbour.connect()

async function begin(client) {
  await client.query('BEGIN')
  if (mode === 'local') await client.query("SET LOCAL statement_timeout = '2s'")
  const result = await client.query(
    "SELECT pg_backend_pid() AS pid, current_setting('statement_timeout') AS timeout")
  return result.rows[0]
}

async function report(client, session) {
  const start = performance.now()
  let failure
  try {
    await client.query('SELECT pg_sleep(60)')
  } catch (error) {
    if (error.code !== '57014') throw error
    failure = error
  }
  const elapsed_ms = performance.now() - start
  await client.query(failure ? 'ROLLBACK' : 'COMMIT')
  return { ...session, elapsed_ms, error: failure?.message ?? null, code: failure?.code }
}

// Pin the most recently returned server so the original client gets a different one.
const first = await begin(neighbour)
const second = await begin(app)
assert.notEqual(first.pid, second.pid)
const [original, other] = await Promise.all([report(app, second), report(neighbour, first)])
assert.equal(Boolean(original.error), mode !== 'leak')
assert.ok(other.error)
const after = (await app.query('SHOW statement_timeout')).rows[0].statement_timeout
console.log(JSON.stringify({ original, other, after }))
app.release()
await pool.end()
await neighbour.end()
