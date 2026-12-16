import pg from 'pg'
import { setTimeout as wait } from 'node:timers/promises'

const mode = process.argv[2]
const ddl = new pg.Client()
const monitor = new pg.Client()
const writers = new pg.Pool({ max: 6, application_name: 'signup' })
await ddl.connect()
await monitor.connect()
const attempts = []
const samples = []
let running = true

async function signup(id) {
  const start = Date.now()
  const client = await writers.connect()
  const checkout = Date.now()
  try {
    await client.query('INSERT INTO users(email) VALUES ($1)', ['new' + id + '@example.org'])
    return { start, checkout, end: Date.now(), pid: client.processID }
  } finally {
    client.release()
  }
}

async function sampleWriters() {
  while (running) {
    const { rows } = await monitor.query(`
      SELECT floor(extract(epoch FROM statement_timestamp())*1000)::bigint AS ms,
             pid, wait_event_type, wait_event
      FROM pg_stat_activity
      WHERE application_name='signup' AND state='active'`)
    samples.push(...rows)
    await wait(10)
  }
}

async function expectError(query) {
  try {
    await ddl.query(query)
  } catch (error) {
    return { query, message: error.message, code: error.code, detail: error.detail }
  }
  throw Error('unexpected success')
}

const sampling = sampleWriters()
const writer = setInterval(() => attempts.push(signup(attempts.length)), 20)
await wait(1000)
const keyword = mode === 'plain' ? '' : 'CONCURRENTLY'
const start = Date.now()
await ddl.query(`CREATE INDEX ${keyword} by_email ON users(email)`)
const end = Date.now()
await wait(1000)
clearInterval(writer)
const inserts = await Promise.all(attempts)
running = false
await sampling
const result = { mode, start, end, inserts, samples }
if (process.argv[3] === 'errors') {
  await ddl.query('BEGIN')
  result.inside = await expectError('CREATE INDEX CONCURRENTLY bad ON users(email)')
  await ddl.query('ROLLBACK')
  result.invalid = await expectError('CREATE UNIQUE INDEX CONCURRENTLY broken ON users(email) WHERE duplicate')
}
console.log(JSON.stringify(result))
await writers.end()
await monitor.end()
await ddl.end()
