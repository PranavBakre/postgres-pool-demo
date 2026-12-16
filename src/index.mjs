import pg from 'pg'
import { setTimeout as wait } from 'node:timers/promises'

const ddl = new pg.Client()
const writers = new pg.Pool({ max: 6 })
await ddl.connect()
const attempts = []
const builds = []
let sequence = 0

async function signup(mode) {
  const start = Date.now()
  const email = 'new' + (++sequence) + '@example.org'
  await writers.query('INSERT INTO users(email) VALUES ($1)', [email])
  return { mode, start, end: Date.now() }
}

for (const mode of ['plain', 'concurrent']) {
  const writer = setInterval(() => attempts.push(signup(mode)), 20)
  await wait(1000)
  const keyword = mode === 'plain' ? '' : 'CONCURRENTLY'
  const start = Date.now()
  await ddl.query(`CREATE INDEX ${keyword} by_email ON users(email)`)
  builds.push({ mode, start, end: Date.now() })
  await wait(1000)
  clearInterval(writer)
  await Promise.all(attempts)
  await ddl.query('DROP INDEX by_email')
}

async function expectError(query) {
  try {
    await ddl.query(query)
  } catch (error) {
    return { query, message: error.message, code: error.code, detail: error.detail }
  }
  throw Error('unexpected success')
}

await ddl.query('BEGIN')
const inside = await expectError('CREATE INDEX CONCURRENTLY bad ON users(email)')
await ddl.query('ROLLBACK')
const invalid = await expectError('CREATE UNIQUE INDEX CONCURRENTLY broken ON users(email) WHERE duplicate')
console.log(JSON.stringify({ builds, inside, invalid, attempts: await Promise.all(attempts) }))
await writers.end()
await ddl.end()
