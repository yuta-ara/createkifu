import fs from "node:fs";
import { importKI2 } from "tsshogi";
const source=fs.readFileSync(0,"utf8");
const record=importKI2(source);
if(record instanceof Error) throw record;
const sfen=record.position.sfen;
if(typeof sfen !== "string") throw Error("Missing initial SFEN");
const moves=[];
while(record.goForward()){
  const m=record.current.move;
  if(typeof m.usi !== "string") {
    if (typeof m === "object" && m && (m.from || m.to)) throw Error("Missing USI");
    break;
  }
  if(!/^(?:[1-9][a-i][1-9][a-i]\+?|[PLNSGBR]\*[1-9][a-i])$/.test(m.usi)) throw Error("Invalid move USI");
  moves.push(m.usi);
}
process.stdout.write(JSON.stringify({sfen,moves}));
