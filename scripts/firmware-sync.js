import { copyFile } from "node:fs/promises";
for (const target of ["board", "demo"])
  await copyFile(
    new URL("../firmware/shared/CommandProtocol.h", import.meta.url),
    new URL(`../firmware/${target}/CommandProtocol.h`, import.meta.url),
  );
console.log("Đã đồng bộ CommandProtocol.h vào hai sketch Arduino.");
