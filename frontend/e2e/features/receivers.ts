// Local receivers for what OpenInvento sends. Nothing leaves this machine.
import { createHmac } from 'node:crypto'
import { createServer as createHttpServer, type IncomingHttpHeaders } from 'node:http'
import { createServer as createTcpServer, type AddressInfo } from 'node:net'

export type Received = { path: string; headers: IncomingHttpHeaders; body: string }

/** Takes HTTP requests. `answers` are the next status codes, then it says 200. */
export async function startHttpReceiver() {
  const requests: Received[] = []
  const answers: number[] = []
  const server = createHttpServer((request, response) => {
    let body = ''
    request.setEncoding('utf8')
    request.on('data', (part: string) => { body += part })
    request.on('end', () => {
      requests.push({ path: request.url ?? '', headers: request.headers, body })
      response.writeHead(answers.shift() ?? 200).end()
    })
  })
  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve))
  const { port } = server.address() as AddressInfo
  return {
    port, requests, answers,
    close: () => new Promise<void>((resolve) => { server.close(() => resolve()); server.closeAllConnections() }),
  }
}

/** Takes emails on the port that the backend has as its mail server. */
export async function startMailReceiver() {
  const messages: string[] = []
  const server = createTcpServer((socket) => {
    let buffer = ''
    let message: string[] | null = null
    socket.setEncoding('utf8')
    socket.on('error', () => undefined)
    socket.write('220 test\r\n')
    socket.on('data', (part: string) => {
      buffer += part
      for (let end = buffer.indexOf('\r\n'); end >= 0; end = buffer.indexOf('\r\n')) {
        const line = buffer.slice(0, end)
        buffer = buffer.slice(end + 2)
        if (message) {
          if (line !== '.') { message.push(line); continue }
          messages.push(message.join('\n'))
          message = null
          socket.write('250 taken\r\n')
        } else if (line.toUpperCase() === 'DATA') {
          message = []
          socket.write('354 go on\r\n')
        } else if (line.toUpperCase() === 'QUIT') {
          socket.end('221 bye\r\n')
        } else {
          socket.write('250 ok\r\n')
        }
      }
    })
  })
  await new Promise<void>((resolve) => server.listen(Number(process.env.E2E_SMTP_PORT), '127.0.0.1', resolve))
  return { messages, close: () => new Promise<void>((resolve) => { server.close(() => resolve()) }) }
}

/** The signature that a receiver of a webhook expects. */
export const expectedSignature = (key: string, { headers, body }: Received) =>
  `sha256=${createHmac('sha256', key).update(`${String(headers['x-openinvento-timestamp'])}.${body}`).digest('hex')}`
