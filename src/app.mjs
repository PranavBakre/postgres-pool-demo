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

async function orders() {
  const client = await pool.connect()
  let committed = false
  try {
    await client.query('BEGIN')
    await client.query(query, [42])
    if (hold) await payment()
    await client.query('COMMIT')
    committed = true
  } finally {
    client.release(!committed)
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

setInterval(() => console.log('sample', Date.now(), pool.waitingCount, pool.totalCount), 1000)
http.createServer(async (req, res) => {
  if (req.url !== '/orders') return res.writeHead(404).end()
  if (partial && !pool.idleCount) return res.writeHead(503).end('pool warmup failed')
  try {
    await orders()
    res.end('ok')
  } catch (error) {
    console.error(error.code, error.message)
    res.writeHead(503).end(error.message)
  }
}).listen(8080, () => console.log('ready', pool.totalCount))
