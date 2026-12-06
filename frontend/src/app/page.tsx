import { BackendStatus } from "@/components/BackendStatus";

export default function Home() {
  return (
    <main className="mx-auto w-full max-w-3xl flex-1 p-8">
      <h1 className="text-2xl font-semibold">AI Pipeline and Evaluation Platform</h1>
      <p className="mt-1 text-sm text-zinc-600">
        Build, run, evaluate and compare AI pipelines.
      </p>
      <section className="mt-8 rounded-lg border border-zinc-200 p-4">
        <h2 className="mb-3 text-sm font-medium uppercase tracking-wide text-zinc-500">
          Backend status
        </h2>
        <BackendStatus />
      </section>
    </main>
  );
}
