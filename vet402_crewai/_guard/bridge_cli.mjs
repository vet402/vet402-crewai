#!/usr/bin/env node
/** JSON stdin bridge to vendored @vet402/guard-core (ESM). */
import { readFileSync } from "node:fs"
import * as lib from "./vendor/guard-core/index.js"

const bare = (url) => {
  try {
    return lib.bareUrl(url)
  } catch {
    return ""
  }
}

async function guardOne({ url, method }, known) {
  const verb = lib.normalizeMethod(method || "GET") ?? "GET"
  let record
  let fresh = false
  if (!url) {
    record = lib.unreadableUrlRecord(verb)
  } else {
    const address = bare(url)
    record = known.find((k) => address && k.url === address && k.method === verb)?.record
    if (!record) {
      record = await lib.check(url, method || "GET")
      fresh = true
    }
  }
  const { outcome } = lib.decide([record], { canAsk: true, unknownPolicy: "ask" }, [verb])
  const shown = record.method || verb
  return { outcome, text: lib.describe(record, shown), url: record.url || "", method: shown, fresh, record }
}

async function run(req) {
  lib.configureClient(req.config)
  switch (req.op) {
    case "version":
      return { node: process.versions.node }
    case "guard": {
      const items = []
      for (const payment of req.payments) items.push(await guardOne(payment, req.known ?? []))
      return items
    }
    case "find":
      return await lib.find(req.query)
    case "extractFromTool":
      return lib.extractFromTool(req.toolName, req.args, req.map)
    case "extractPayments":
      return [req.command].flat().flatMap((command) => lib.extractPayments(command))
    default:
      throw new Error(`unknown op ${req.op}`)
  }
}

try {
  const out = await run(JSON.parse(readFileSync(0, "utf8")))
  process.stdout.write(JSON.stringify(out))
} catch (err) {
  process.stderr.write(JSON.stringify({ error: err instanceof Error ? err.message : String(err) }))
  process.exitCode = 1
}
