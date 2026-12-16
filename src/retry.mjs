import pg from 'pg'
import { randomUUID } from 'node:crypto'
import { setTimeout as wait } from 'node:timers/promises'

const db = new pg.Client()
await db.connect()
const url = 'http://payments:8080/charges'

async function search(order) {
  const response = await fetch(url + '?order_id=' + order)
  return response.json()
}

async function pay(order, fail) {
  const { rows } = await db.query('SELECT payment_key FROM checkout WHERE order_id=$1', [order])
  const key = rows[0].payment_key ?? randomUUID()
  console.error('post', Date.now(), order, key)
  try {
    const response = await fetch(url, {
      method: 'POST',
      headers: { 'Idempotency-Key': key, 'X-Timeout': fail ? 'yes' : 'no' },
      signal: AbortSignal.timeout(500),
      body: JSON.stringify({ metadata: { order_id: order } }),
    })
    const charge = await response.json()
    console.error('received', Date.now(), order, charge.id)
    if (fail || !response.ok) throw Error('unexpected gateway response')
  } catch (error) {
    if (!fail || error.name !== 'TimeoutError') throw error
    console.error('timeout', Date.now(), order, error.message)
  }
}

const results = {}
for (const order of ['new', 'saved', 'expired', 'reconciled']) {
  await db.query('INSERT INTO checkout VALUES ($1,$2)', [order, order === 'new' ? null : randomUUID()])
  await pay(order, true)
  if (['expired', 'reconciled'].includes(order)) await wait(Number(process.env.TTL_MS))
  if (order === 'reconciled' && (await search(order)).length) {
    console.error('skip retry', Date.now(), order)
  } else {
    await pay(order, false)
  }
  results[order] = await search(order)
}
console.log(JSON.stringify(results))
await db.end()
