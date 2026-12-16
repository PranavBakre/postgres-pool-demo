import http from 'k6/http'
import exec from 'k6/execution'
import { Counter } from 'k6/metrics'

const arrivals = new Counter('arrivals')

const rate = Number(__ENV.RATE)
const warm = Number(__ENV.WARM_SECONDS)
const duration = __ENV.SECONDS_RUN + 's'
const growing = __ENV.OPEN === 'yes'
const scenario = __ENV.RAMP === 'yes'
  ? { executor: 'ramping-arrival-rate', startRate: 100, stages: [{ duration, target: rate }] }
  : { executor: 'constant-arrival-rate', rate, duration }

const dropped = 'dropped_iterations{scenario:measured}'
export const options = {
  scenarios: {
    warmup: {
      executor: 'constant-arrival-rate', rate: growing ? 20 : rate,
      duration: warm + 's', preAllocatedVUs: growing ? 60 : Number(__ENV.VUS),
      gracefulStop: '3s',
    },
    measured: {
      ...scenario, startTime: warm + 's', preAllocatedVUs: Number(__ENV.VUS),
      gracefulStop: growing ? '0s' : '10s',
    },
  },
  thresholds: { [dropped]: ['count>=0'] },
  discardResponseBodies: true,
  dns: { select: 'roundRobin' },
}

export default function () {
  const { name, startTime, iterationInTest: id } = exec.scenario
  const measuring = name === 'measured'
  if (id === 0) console.log([name, startTime].join(','))
  const start = Date.now()
  if (measuring) arrivals.add(1)
  if (measuring && growing) console.log(['start', start, id].join(','))
  const epoch = measuring ? startTime : startTime + warm * 1000
  const response = http.get('http://app:8080/orders', {
    headers: { 'X-Window': String(epoch), 'X-Phase': name },
  })
  if (measuring) console.log([id, start, Date.now(), response.status, response.timings.duration].join(','))
}

export function handleSummary(data) {
  return { stdout: JSON.stringify({
    dropped: data.metrics[dropped].values.count,
    arrivals: data.metrics.arrivals.values.count,
  }) }
}
