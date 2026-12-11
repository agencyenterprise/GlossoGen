import { BenchmarkRunPage } from "@/features/benchmark/benchmark-run-page";

/** One run the public benchmark lists, viewable without signing in. */
export default async function PublicBenchmarkRunPage({
  params,
}: {
  params: Promise<{ scenario: string; runNumber: string }>;
}) {
  const { scenario, runNumber } = await params;
  return (
    <BenchmarkRunPage
      key={`${scenario}/${runNumber}`}
      scenarioName={scenario}
      runNumber={runNumber}
    />
  );
}
