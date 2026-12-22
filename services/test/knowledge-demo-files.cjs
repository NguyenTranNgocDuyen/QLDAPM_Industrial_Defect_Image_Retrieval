const fs = require("node:fs/promises");
const path = require("node:path");
const { demoFiles } = require("./knowledge-demo.cjs");
async function main() {
  const dir = path.resolve(__dirname, "../.local/knowledge-demo");
  await fs.mkdir(dir, { recursive: true });
  const { documents, workbook } = await demoFiles();
  for (const d of documents) {
    for (const [i, bytes] of d.versions.entries())
      await fs.writeFile(
        path.join(dir, d.name + "-v" + (i + 1) + ".docx"),
        bytes,
      );
  }
  await fs.writeFile(path.join(dir, "bang-gia-demo.xlsx"), workbook);
  console.log("Generated demo files in", dir);
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
