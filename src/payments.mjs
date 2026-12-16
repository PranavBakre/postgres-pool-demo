import http from 'node:http'

const charges = []
const keys = new Map()
const ttl = Number(process.env.TTL_MS || 86400000)

http.createServer(async (req, res) => {
  const url = new URL(req.url, 'http://payments')
  if (url.pathname === '/charges') {
    res.setHeader('Content-Type', 'application/json')
    if (req.method === 'GET') {
      const order = url.searchParams.get('order_id')
      const matches = charges.filter(c => c.metadata.order_id === order)
      console.log('search', Date.now(), order, matches.length)
      return res.end(JSON.stringify(matches))
    }
    if (req.method !== 'POST') return res.writeHead(405).end()
    let body = ''
    for await (const chunk of req) body += chunk
    let metadata
    try {
      metadata = JSON.parse(body).metadata
    } catch {
      return res.writeHead(400).end()
    }
    if (!metadata?.order_id) return res.writeHead(400).end()
    const key = req.headers['idempotency-key']
    const now = Date.now()
    let charge = keys.get(key)
    if (!charge || now - charge.created >= ttl) {
      charge = { id: charges.length + 1, metadata, created: now }
      charges.push(charge)
      if (key) keys.set(key, charge)
      console.log('charge', now, JSON.stringify(charge), key)
    } else {
      console.log('replay', now, charge.id, key)
    }
    if (req.headers['x-timeout'] === 'yes') return
    return res.end(JSON.stringify(charge))
  }
  setTimeout(() => res.end('paid'), Number(process.env.PAYMENT_MS || 200))
}).listen(8080)
