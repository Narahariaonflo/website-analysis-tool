async (options) => {
  const result = await axe.run(document, {
    runOnly: { type: "tag", values: options.tags },
    rules: Object.fromEntries(options.disabledRules.map((id) => [id, { enabled: false }])),
    iframes: false,
    preload: false,
  });
  const ids = (items) => items.map((item) => item.id);
  const node = (item) => ({
    selector: item.target.flat().join(" >>> "),
    html: (item.html || "").slice(0, options.maxSnippetChars),
    detail: (item.failureSummary || "").slice(0, options.maxDetailChars),
  });
  return {
    engineVersion: result.testEngine.version,
    violations: result.violations.map((rule) => ({
      id: rule.id,
      impact: rule.impact,
      help: rule.help,
      tags: rule.tags,
      nodeCount: rule.nodes.length,
      nodes: rule.nodes.slice(0, options.maxNodesPerRule).map(node),
    })),
    incomplete: ids(result.incomplete),
    passes: ids(result.passes),
    inapplicable: ids(result.inapplicable),
  };
}
