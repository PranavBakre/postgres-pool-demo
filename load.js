import http from 'k6/http'
import exec from 'k6/execution'

const duration = __ENV.SECONDS_RUN + 's'
const rate = Number(__ENV.RATE)
const scenario = __ENV.RAMP === 'yes'
  ? { executor: 'ramping-arrival-rate', startRate: 100, stages: [{ duration, target: rate }] }
  : { executor: 'constant-arrival-rate', rate, duration }

export const options = {
  scenarios: {
    orders: {
      ...scenario, timeUnit: '1s', preAllocatedVUs: Number(__ENV.VUS),
      gracefulStop: __ENV.OPEN === 'yes' ? '0s' : '42s',
    }
  },
  discardResponseBodies: true,
  dns: { select: 'roundRobin' },
}

export default function () {
  const start = Date.now()
  if (__ENV.OPEN === 'yes') console.log(['start', exec.scenario.startTime, start, exec.scenario.iterationInTest].join(','))
  const response = http.get('http://app:8080/orders')
  const fields = [exec.scenario.startTime, start, Date.now(), response.status, response.timings.duration]
  if (__ENV.OPEN === 'yes') fields.push(exec.scenario.iterationInTest)
  console.log(fields.join(','))
}

export function handleSummary(data) {
  const metrics = data.metrics
  return { stdout: JSON.stringify({
    requests: metrics.http_reqs.values.count,
    dropped: metrics.dropped_iterations?.values.count || 0,
    iterations: metrics.iterations.values.count,
  }) }
}
