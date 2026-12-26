import { readFileSync } from "node:fs"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"
import { extractPayments } from "../vet402_crewai/_guard/vendor/guard-core/index.js"
import { vectorFailures } from "../../../core/repo/tests/checks.mjs"

const here = dirname(fileURLToPath(import.meta.url))
const vectors = JSON.parse(readFileSync(join(here, "../../../core/repo/vectors/shell.json"), "utf8"))
const failures = vectorFailures(extractPayments)
if (failures.length) {
  console.error(JSON.stringify(failures.slice(0, 5), null, 2))
  process.exit(1)
}
console.log("vectors_ok", vectors.payment_must_include_B.length)