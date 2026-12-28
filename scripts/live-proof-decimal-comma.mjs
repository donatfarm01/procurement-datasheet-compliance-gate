// Live proof for the decimal-comma fix (steward feedback, 28 Dec 2026):
// a datasheet quoting "2,5 hours" against a mandatory 12-hour battery
// minimum must NOT become COMPLIANT (comma stripping used to yield 25).
// Fresh throwaway account; free Studionet GEN only.
// Usage: CONTRACT=0x... DATASHEET_URL=https://... node scripts/live-proof-decimal-comma.mjs
import { createClient, createAccount, generatePrivateKey, isSuccessful } from "genlayer-js";
import { studionet } from "genlayer-js/chains";

const address = process.env.CONTRACT;
const url = process.env.DATASHEET_URL;
if (!address || !url) throw new Error("set CONTRACT and DATASHEET_URL");
const account = createAccount(generatePrivateKey());
const client = createClient({ chain: studionet, account });
console.log("fresh account", account.address);
console.log("contract", address);
console.log("datasheet", url);

async function write(functionName, args) {
  const estimate = await client.estimateTransactionFees();
  const fees = { distribution: estimate.distribution, feeValue: estimate.feeValue };
  const hash = await client.writeContract({ address, functionName, args, fees });
  const tx = await client.waitForFinalization({ hash });
  if (!isSuccessful(tx)) throw new Error(`${functionName} failed: ${tx.statusName} ${tx.txExecutionResultName}`);
  console.log(functionName, "tx", hash, "result", JSON.stringify(tx.txDataDecoded ?? null));
  return tx;
}
const read = (functionName, args) => client.readContract({ address, functionName, args });

await write("create_tender", ["Decimal-comma regression tender"]);
await write("add_requirement", ["0", "BATTERY_LIFE", "AT_LEAST", "12", "NORMAL_OPERATION", "MANDATORY"]);
await write("add_requirement", ["0", "WEIGHT", "AT_MOST", "2", "STANDARD_RATING", "PREFERRED"]);
await write("submit_bid", ["0", "DecimalComma", url]);
await write("evaluate_bid", ["0", "0"]);
console.log("get_verdict", await read("get_verdict", ["0", "0"]));
console.log("is_compliant", await read("is_compliant", ["0", "0"]));
console.log("get_tender", await read("get_tender", ["0"]));
