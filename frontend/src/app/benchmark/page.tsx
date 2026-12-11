import { BenchmarkPage } from "@/features/benchmark/benchmark-page";

/** The public benchmark: no sign-in, read from the `/api/public/` routes. */
export default function PublicBenchmarkPage() {
  return <BenchmarkPage />;
}
