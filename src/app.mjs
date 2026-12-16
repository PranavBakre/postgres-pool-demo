import http from 'node:http'
import pg from 'pg'

const max = Number(process.env.POOL_SIZE || 20)
const warm = process.env.WARM === 'true'
const hold = process.env.HOLD_DURING_PAYMENT === 'true'
const pool = new pg.Pool({ max, min: warm ? max : 0 })
const query = 'SELECT sum(amount) FROM orders WHERE customer = $1'

function payment() {
  return new Promise((resolve, reject) => {
    http.get('http://payments:8080/', response => {
      response.resume()
      response.on('end', resolve)
    }).on('error', reject)
  })
}

let epoch
const samples = new Map()

function logSecond(second) {
  const remaining = epoch + (second + 1) * 1000 - Date.now()
  if (remaining > 0) return setTimeout(logSecond, remaining, second)
  const sample = samples.get(second) ?? { count: 0, sum: 0 }
  console.log('sample', second, pool.waitingCount, pool.totalCount, sample.count, sample.sum)
  samples.delete(second)
  setTimeout(logSecond, epoch + (second + 2) * 1000 - Date.now(), second + 1)
}

async function orders(measuring) {
  const client = await pool.connect()
  const checkout = performance.now()
  let committed = false
  try {
    await client.query('BEGIN')
    await client.query(query, [42])
    if (hold) await payment()
    await client.query('COMMIT')
    committed = true
  } finally {
    client.release(!committed)
    if (measuring) {
      const elapsed = performance.now() - checkout
      const second = Math.floor((Date.now() - epoch) / 1000)
      const sample = samples.get(second) ?? { count: 0, sum: 0 }
      sample.count++
      sample.sum += elapsed
      samples.set(second, sample)
    }
  }
  if (!hold) await payment()
}

let partial = false
if (warm) {
  const attempts = await Promise.allSettled(Array.from({ length: max }, () => pool.connect()))
  for (const attempt of attempts) {
    if (attempt.status === 'fulfilled') attempt.value.release()
    else console.error(attempt.reason.code, attempt.reason.message)
  }
  partial = pool.totalCount < max
}

http.createServer(async (req, res) => {
  if (req.url !== '/orders') return res.writeHead(404).end()
  if (!epoch && req.headers['x-window']) {
    epoch = Number(req.headers['x-window'])
    setTimeout(logSecond, epoch + 1000 - Date.now(), 0)
  }
  if (partial && !pool.idleCount) return res.writeHead(503).end('pool warmup failed')
  try {
    await orders(req.headers['x-phase'] === 'measured')
    res.end('ok')
  } catch (error) {
    console.error(error.code, error.message)
    res.writeHead(503).end(error.message)
  }
}).listen(8080, () => console.log('ready', pool.totalCount))
