/* Preloaded by the opt-in local E2E runner, never by the product. No network calls to Gemini. */
if (process.env.KNOWLEDGE_TEST_FIXTURE === "1") {
  const real = globalThis.fetch;
  const failed = new Set();
  globalThis.fetch = async (resource, init) => {
    const url = new URL(typeof resource === "string" ? resource : resource.url);
    if (url.hostname !== "generativelanguage.googleapis.com")
      return real(resource, init);
    const data = JSON.parse(init.body);
    if (url.pathname.endsWith(":batchEmbedContents")) {
      if (data.requests.some((r) => r.outputDimensionality !== 768))
        throw new Error("wrong vector dimension");
      const key = data.requests.map((r) => r.content.parts[0].text).join("\n");
      if (key.includes("FAIL_ONCE_RAG") && !failed.has(key)) {
        failed.add(key);
        return new Response("{}", { status: 503 });
      }
      const v = Array.from({ length: 768 }, (_, i) => (i === 0 ? 1 : 0));
      return Response.json({
        embeddings: data.requests.map(() => ({ values: v })),
      });
    }
    if (url.pathname.endsWith(":generateContent")) {
      const { question, snippets } = JSON.parse(data.contents[0].parts[0].text);
      if (!snippets.every((s) => s.title && s.section))
        throw new Error("Missing document context");
      if (question.includes("FAIL_GEN_RAG"))
        return new Response("{}", { status: 503 });
      if (question.includes("NO_SOURCE_RAG"))
        return Response.json({
          candidates: [
            { content: { parts: [{ text: JSON.stringify({ quotes: [] }) }] } },
          ],
        });
      const s = snippets.find((x) => x.content.includes("Thời hạn:"));
      const quote = s?.content.match(
        /Linh kiện:.*?\| Thời hạn: \d+ tháng/,
      )?.[0];
      return Response.json({
        candidates: [
          {
            content: {
              parts: [
                {
                  text: JSON.stringify({
                    quotes:
                      s && quote
                        ? [
                            { id: s.id, quote },
                            { id: "outside", quote: "not allowed" },
                          ]
                        : [],
                  }),
                },
              ],
            },
          },
        ],
      });
    }
    throw new Error("Unexpected Gemini operation");
  };
}
