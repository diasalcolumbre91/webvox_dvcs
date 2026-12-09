const fs = require("node:fs");
const path = require("node:path");
const root = path.join(__dirname, "..");
const dependencies = path.join(root, "pesquisa", "testdeps-js", "node_modules");
const mapCoverage = require(path.join(dependencies, "istanbul-lib-coverage")).createCoverageMap;
const convert = require(path.join(dependencies, "v8-to-istanbul"));

async function summarize(filename, trace, reportFile) {
    const file = path.join(root, filename);
    const map = mapCoverage({});
    const collection = JSON.parse(fs.readFileSync(path.join(root, "pesquisa", trace), "utf8"));
    for (const functions of collection) {
        const converter = convert(file);
        await converter.load();
        converter.applyCoverage(functions);
        map.merge(converter.toIstanbul());
    }
    const coverage = map.fileCoverageFor(file);
    const summary = coverage.toSummary().toJSON();
    const missing = Object.entries(coverage.getLineCoverage()).filter(([, count]) => !count).map(([line]) => Number(line));
    const report = {file: filename, ...summary, linhasSemCobertura: missing};
    fs.writeFileSync(path.join(root, "pesquisa", reportFile), JSON.stringify(report, null, 2));
    console.log(`${filename}, linhas: ${summary.lines.covered}/${summary.lines.total} (${summary.lines.pct}%).`);
    console.log("Linhas sem cobertura:", missing.join(", ") || "nenhuma");
    if (summary.lines.covered * 100 <= summary.lines.total * 90) process.exitCode = 1;
}

async function main() {
    await summarize("pagina.js", "cobertura-v8.json", "cobertura-javascript.json");
    await summarize("midia.js", "cobertura-midia-v8.json", "cobertura-midia.json");
}

main().catch(error => {
    console.error(error);
    process.exitCode = 1;
});
