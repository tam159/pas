"use client";

import { useState, useCallback } from "react";
import { Upload, Settings, TrendingUp, CheckCircle2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Progress } from "@/components/ui/progress";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { useDropzone } from "react-dropzone";
import { api, type TierInfo, type JobResponse } from "@/lib/api";
import { formatBytes, getTierColor } from "@/lib/utils";

type Step = "upload" | "criteria" | "processing" | "results";

export default function Home() {
  const [currentStep, setCurrentStep] = useState<Step>("upload");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [tierInfo, setTierInfo] = useState<TierInfo>({
    tier_1: {
      tier_number: 1,
      tier_name: "Mid-Market Hunters / GTM Builders",
      title_examples: "Mid-Market AE, Sr. AE",
      description:
        "Fast, gritty new logo hunters. Operate in ambiguity, build pipeline from scratch, and drive six-figure ACV deals.",
      key_indicators:
        "6–10+ yrs experience | Proven $100k+ ACV wins | ABM/programmatic fluency | CRM rigor, outbound discipline | Builder mentality; thrives in ambiguity",
    },
    tier_2: {
      tier_number: 2,
      tier_name: "Enterprise AE (Execution-Heavy, Less Builder)",
      title_examples: "Enterprise AE",
      description:
        "Experienced with long-cycle enterprise deals. Excellent at execution, procurement, and multithreading, but less likely to originate pipeline.",
      key_indicators:
        "6–12 yrs experience | Closed $150k–250k+ ACVs | Strong at deal management, less GTM-led | Comfortable with enterprise complexity",
    },
    tier_3: {
      tier_number: 3,
      tier_name: "Too Senior, Too Junior, or Misaligned Roles",
      title_examples: "Strategic AE, Director of Sales, SDR, BDR, AM, Analyst, Consultant",
      description:
        "Not a fit for this motion. Too far from hands-on hunting (too senior) or too junior/inexperienced.",
      key_indicators:
        "<5 yrs experience or >12 yrs but not closing | No quota-carrying or ACV ownership | No net-new logo hunting experience",
    },
  });
  const [jobId, setJobId] = useState<string | null>(null);
  const [jobData, setJobData] = useState<JobResponse | null>(null);
  const [progress, setProgress] = useState(0);
  const [progressMessage, setProgressMessage] = useState("");
  const [error, setError] = useState<string | null>(null);

  // File upload handler
  const onDrop = useCallback((acceptedFiles: File[]) => {
    if (acceptedFiles.length > 0 && acceptedFiles[0]) {
      setSelectedFile(acceptedFiles[0]);
      setError(null);
    }
  }, []);

  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop,
    accept: { "text/csv": [".csv"] },
    maxFiles: 1,
    maxSize: 100 * 1024 * 1024, // 100MB
  });

  // Submit job
  const handleSubmit = async () => {
    if (!selectedFile) {
      setError("Please select a CSV file");
      return;
    }

    setCurrentStep("processing");
    setError(null);

    try {
      const job = await api.uploadJob(selectedFile, tierInfo);
      setJobId(job.id);
      setJobData(job);

      // Start progress monitoring
      monitorProgress(job.id);
    } catch (err) {
      const errorMessage =
        err && typeof err === "object" && "response" in err
          ? (err as { response?: { data?: { detail?: string } } }).response?.data?.detail ||
            "Failed to upload job"
          : "Failed to upload job";
      setError(errorMessage);
      setCurrentStep("criteria");
    }
  };

  // Monitor progress via EventSource
  const monitorProgress = (id: string) => {
    const sseUrl = api.getProgressStreamUrl(id);
    console.log("📡 [SSE] Connecting to:", sseUrl);

    const eventSource = new EventSource(sseUrl);

    eventSource.onopen = () => {
      console.log("✅ [SSE] Connection opened successfully");
    };

    // Handler for processing progress events
    const handleProgressEvent = (event: MessageEvent) => {
      console.log("📨 [SSE] Received event:", event);
      console.log("📦 [SSE] Event data:", event.data);

      try {
        const data = JSON.parse(event.data);
        console.log("🔍 [SSE] Parsed data:", data);

        // Update progress percentage and message
        if (data.percentage !== undefined) {
          console.log(`📊 [SSE] Setting progress to: ${data.percentage}%`);
          setProgress(data.percentage);
        } else {
          console.warn("⚠️  [SSE] No percentage in data:", data);
        }

        // Format progress message
        if (data.message) {
          console.log(`💬 [SSE] Setting message: ${data.message}`);
          setProgressMessage(data.message);
        } else if (data.stage && data.processed !== undefined && data.total !== undefined) {
          const stageLabel = data.stage === "rule_filtering" ? "Filtering" : "LLM Classification";
          const message = `${stageLabel}: ${data.processed}/${data.total}`;
          console.log(`💬 [SSE] Setting message: ${message}`);
          setProgressMessage(message);
        }

        // Check for completion
        if (data.status === "completed" || data.stage === "completed") {
          console.log("🎉 [SSE] Job completed! Closing connection and fetching results");
          eventSource.close();
          setProgress(100);
          fetchJobResults(id);
        }
      } catch (err) {
        console.error("❌ [SSE] Error parsing progress data:", err);
        console.error("❌ [SSE] Raw event data:", event.data);
      }
    };

    // Listen for both unnamed messages and "progress" events
    eventSource.onmessage = handleProgressEvent;
    eventSource.addEventListener("progress", handleProgressEvent);
    eventSource.addEventListener("completed", (event) => {
      console.log("🎉 [SSE] Received 'completed' event");
      handleProgressEvent(event);
    });

    eventSource.onerror = (err) => {
      console.error("❌ [SSE] Connection error:", err);
      console.error("❌ [SSE] EventSource readyState:", eventSource.readyState);

      // EventSource readyState: 0 = CONNECTING, 1 = OPEN, 2 = CLOSED
      // Don't close immediately on error - EventSource auto-reconnects unless readyState is CLOSED
      if (eventSource.readyState === 2) {
        // ReadyState 2 = CLOSED, connection failed permanently
        console.log(
          "🔌 [SSE] Connection permanently closed (readyState=2), falling back to polling..."
        );
        eventSource.close();

        // Fallback to polling
        const interval = setInterval(async () => {
          try {
            const job = await api.getJobStatus(id);
            console.log("🔄 [Polling] Job status:", job.status);

            // Update progress from job.progress if available
            if (job.progress && typeof job.progress === "object") {
              const progressData = job.progress as Record<string, unknown>;
              if (typeof progressData.percentage === "number") {
                setProgress(progressData.percentage);
              }
              if (typeof progressData.message === "string") {
                setProgressMessage(progressData.message);
              }
            }

            if (job.status === "completed") {
              clearInterval(interval);
              setProgress(100);
              fetchJobResults(id);
            } else if (job.status === "failed") {
              clearInterval(interval);
              setError(job.error_message || "Job failed");
            }
          } catch (err) {
            console.error("❌ [Polling] Error polling job status:", err);
          }
        }, 2000);
      } else if (eventSource.readyState === 0) {
        // ReadyState 0 = CONNECTING, this is normal, EventSource will retry
        console.log("⏳ [SSE] Connection still connecting (readyState=0), will auto-retry...");
      } else {
        // ReadyState 1 = OPEN, transient error, EventSource will reconnect
        console.log(
          "🔄 [SSE] Connection error but still open (readyState=1), will auto-reconnect..."
        );
      }
    };
  };

  // Fetch final results
  const fetchJobResults = async (id: string) => {
    try {
      const job = await api.getJobStatus(id);
      setJobData(job);
      setCurrentStep("results");
    } catch {
      setError("Failed to fetch results");
    }
  };

  // Download results
  const handleDownload = async () => {
    if (!jobId) return;

    try {
      const blob = await api.downloadResults(jobId);
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `results_${jobId}.csv`;
      a.click();
      window.URL.revokeObjectURL(url);
    } catch {
      setError("Failed to download results");
    }
  };

  // Reset for new classification
  const handleReset = () => {
    setCurrentStep("upload");
    setSelectedFile(null);
    setJobId(null);
    setJobData(null);
    setProgress(0);
    setProgressMessage("");
    setError(null);
  };

  return (
    <div className="min-h-screen bg-gradient-to-br from-slate-50 to-slate-100 dark:from-slate-900 dark:to-slate-800">
      <div className="container mx-auto px-4 py-8">
        <div className="mx-auto max-w-4xl">
          {/* Header */}
          <div className="mb-8 text-center">
            <h1 className="mb-2 bg-gradient-to-r from-blue-600 to-purple-600 bg-clip-text text-4xl font-bold text-transparent">
              Candidate Classification System
            </h1>
            <p className="text-slate-600 dark:text-slate-400">
              AI-powered candidate screening using rule-based filtering and LLMs
            </p>
          </div>

          {/* Step Indicator */}
          <div className="mb-8 flex items-center justify-center gap-2">
            {["upload", "criteria", "processing", "results"].map((step, idx) => (
              <div key={step} className="flex items-center">
                <div
                  className={`flex h-8 w-8 items-center justify-center rounded-full ${
                    currentStep === step
                      ? "bg-blue-600 text-white"
                      : idx <= ["upload", "criteria", "processing", "results"].indexOf(currentStep)
                        ? "bg-green-600 text-white"
                        : "bg-slate-300 text-slate-600"
                  }`}
                >
                  {idx + 1}
                </div>
                {idx < 3 && <div className="h-0.5 w-12 bg-slate-300" />}
              </div>
            ))}
          </div>

          {/* Error Alert */}
          {error && (
            <Alert variant="destructive" className="mb-4">
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          )}

          {/* Step 1: Upload */}
          {currentStep === "upload" && (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <Upload className="h-5 w-5" />
                  Upload Candidate CSV
                </CardTitle>
                <CardDescription>Select a CSV file containing candidate profiles</CardDescription>
              </CardHeader>
              <CardContent>
                <div
                  {...getRootProps()}
                  className={`cursor-pointer rounded-lg border-2 border-dashed p-12 text-center transition-colors ${
                    isDragActive
                      ? "border-blue-500 bg-blue-50 dark:bg-blue-900/20"
                      : "border-slate-300 hover:border-slate-400"
                  }`}
                >
                  <input {...getInputProps()} />
                  <Upload className="mx-auto mb-4 h-12 w-12 text-slate-400" />
                  {selectedFile ? (
                    <div>
                      <p className="text-lg font-medium">{selectedFile.name}</p>
                      <p className="text-sm text-slate-500">{formatBytes(selectedFile.size)}</p>
                    </div>
                  ) : (
                    <div>
                      <p className="mb-2 text-lg">Drag & drop your CSV file here</p>
                      <p className="text-sm text-slate-500">or click to browse (max 100MB)</p>
                    </div>
                  )}
                </div>
                <div className="mt-6 flex justify-end">
                  <Button onClick={() => setCurrentStep("criteria")} disabled={!selectedFile}>
                    Next
                  </Button>
                </div>
              </CardContent>
            </Card>
          )}

          {/* Step 2: Tier Criteria */}
          {currentStep === "criteria" && (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <Settings className="h-5 w-5" />
                  Classification Criteria
                </CardTitle>
                <CardDescription>
                  Define tier criteria for candidate classification (4 tiers total)
                </CardDescription>
              </CardHeader>
              <CardContent>
                <div className="overflow-x-auto">
                  <table className="w-full border-collapse">
                    <thead>
                      <tr className="border-b-2 border-slate-300 dark:border-slate-700">
                        <th className="p-3 text-left font-semibold">Tier Number</th>
                        <th className="p-3 text-left font-semibold">Tier Name</th>
                        <th className="p-3 text-left font-semibold">Title Examples</th>
                        <th className="p-3 text-left font-semibold">Description</th>
                        <th className="p-3 text-left font-semibold">Key Indicators</th>
                      </tr>
                    </thead>
                    <tbody>
                      {/* Tier 1 */}
                      <tr className="border-b border-slate-200 dark:border-slate-800">
                        <td className="p-3 align-top font-semibold text-blue-600 dark:text-blue-400">
                          1
                        </td>
                        <td className="p-3 align-top">
                          <Input
                            value={tierInfo.tier_1.tier_name}
                            onChange={(e) =>
                              setTierInfo({
                                ...tierInfo,
                                tier_1: { ...tierInfo.tier_1, tier_name: e.target.value },
                              })
                            }
                            className="min-w-[200px]"
                          />
                        </td>
                        <td className="p-3 align-top">
                          <Input
                            value={tierInfo.tier_1.title_examples}
                            onChange={(e) =>
                              setTierInfo({
                                ...tierInfo,
                                tier_1: { ...tierInfo.tier_1, title_examples: e.target.value },
                              })
                            }
                            className="min-w-[200px]"
                          />
                        </td>
                        <td className="p-3 align-top">
                          <Textarea
                            value={tierInfo.tier_1.description}
                            onChange={(e) =>
                              setTierInfo({
                                ...tierInfo,
                                tier_1: { ...tierInfo.tier_1, description: e.target.value },
                              })
                            }
                            rows={3}
                            className="min-w-[250px]"
                          />
                        </td>
                        <td className="p-3 align-top">
                          <Textarea
                            value={tierInfo.tier_1.key_indicators}
                            onChange={(e) =>
                              setTierInfo({
                                ...tierInfo,
                                tier_1: { ...tierInfo.tier_1, key_indicators: e.target.value },
                              })
                            }
                            rows={3}
                            className="min-w-[250px]"
                          />
                        </td>
                      </tr>

                      {/* Tier 2 */}
                      <tr className="border-b border-slate-200 dark:border-slate-800">
                        <td className="p-3 align-top font-semibold text-green-600 dark:text-green-400">
                          2
                        </td>
                        <td className="p-3 align-top">
                          <Input
                            value={tierInfo.tier_2.tier_name}
                            onChange={(e) =>
                              setTierInfo({
                                ...tierInfo,
                                tier_2: { ...tierInfo.tier_2, tier_name: e.target.value },
                              })
                            }
                            className="min-w-[200px]"
                          />
                        </td>
                        <td className="p-3 align-top">
                          <Input
                            value={tierInfo.tier_2.title_examples}
                            onChange={(e) =>
                              setTierInfo({
                                ...tierInfo,
                                tier_2: { ...tierInfo.tier_2, title_examples: e.target.value },
                              })
                            }
                            className="min-w-[200px]"
                          />
                        </td>
                        <td className="p-3 align-top">
                          <Textarea
                            value={tierInfo.tier_2.description}
                            onChange={(e) =>
                              setTierInfo({
                                ...tierInfo,
                                tier_2: { ...tierInfo.tier_2, description: e.target.value },
                              })
                            }
                            rows={3}
                            className="min-w-[250px]"
                          />
                        </td>
                        <td className="p-3 align-top">
                          <Textarea
                            value={tierInfo.tier_2.key_indicators}
                            onChange={(e) =>
                              setTierInfo({
                                ...tierInfo,
                                tier_2: { ...tierInfo.tier_2, key_indicators: e.target.value },
                              })
                            }
                            rows={3}
                            className="min-w-[250px]"
                          />
                        </td>
                      </tr>

                      {/* Tier 3 */}
                      <tr className="border-b border-slate-200 dark:border-slate-800">
                        <td className="p-3 align-top font-semibold text-orange-600 dark:text-orange-400">
                          3
                        </td>
                        <td className="p-3 align-top">
                          <Input
                            value={tierInfo.tier_3.tier_name}
                            onChange={(e) =>
                              setTierInfo({
                                ...tierInfo,
                                tier_3: { ...tierInfo.tier_3, tier_name: e.target.value },
                              })
                            }
                            className="min-w-[200px]"
                          />
                        </td>
                        <td className="p-3 align-top">
                          <Input
                            value={tierInfo.tier_3.title_examples}
                            onChange={(e) =>
                              setTierInfo({
                                ...tierInfo,
                                tier_3: { ...tierInfo.tier_3, title_examples: e.target.value },
                              })
                            }
                            className="min-w-[200px]"
                          />
                        </td>
                        <td className="p-3 align-top">
                          <Textarea
                            value={tierInfo.tier_3.description}
                            onChange={(e) =>
                              setTierInfo({
                                ...tierInfo,
                                tier_3: { ...tierInfo.tier_3, description: e.target.value },
                              })
                            }
                            rows={3}
                            className="min-w-[250px]"
                          />
                        </td>
                        <td className="p-3 align-top">
                          <Textarea
                            value={tierInfo.tier_3.key_indicators}
                            onChange={(e) =>
                              setTierInfo({
                                ...tierInfo,
                                tier_3: { ...tierInfo.tier_3, key_indicators: e.target.value },
                              })
                            }
                            rows={3}
                            className="min-w-[250px]"
                          />
                        </td>
                      </tr>

                      {/* Tier 4 */}
                      <tr>
                        <td className="p-3 align-top font-semibold text-red-600 dark:text-red-400">
                          4
                        </td>
                        <td className="p-3 align-top">
                          <Input
                            value="Completely Irrelevant"
                            disabled
                            className="min-w-[200px] bg-slate-100 dark:bg-slate-800"
                          />
                        </td>
                        <td className="p-3 align-top" colSpan={3}>
                          <div className="rounded-md bg-slate-100 p-3 text-sm text-slate-600 dark:bg-slate-800 dark:text-slate-400">
                            Auto-assigned to candidates who do not match Tiers 1-3 criteria or are
                            filtered out by rule-based filtering
                          </div>
                        </td>
                      </tr>
                    </tbody>
                  </table>
                </div>

                <div className="mt-6 flex justify-between">
                  <Button variant="outline" onClick={() => setCurrentStep("upload")}>
                    Back
                  </Button>
                  <Button onClick={handleSubmit}>Start Classification</Button>
                </div>
              </CardContent>
            </Card>
          )}

          {/* Step 4: Processing */}
          {currentStep === "processing" && (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <TrendingUp className="h-5 w-5 animate-pulse" />
                  Processing Candidates
                </CardTitle>
                <CardDescription>AI is analyzing and classifying candidates...</CardDescription>
              </CardHeader>
              <CardContent>
                <div className="space-y-4">
                  <Progress value={progress} className="w-full" />
                  <div className="text-center">
                    <p className="text-2xl font-bold">{Math.round(progress)}%</p>
                    <p className="mt-2 text-sm text-slate-500">{progressMessage}</p>
                  </div>
                </div>
              </CardContent>
            </Card>
          )}

          {/* Step 5: Results */}
          {currentStep === "results" && jobData && (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <CheckCircle2 className="h-5 w-5 text-green-600" />
                  Classification Complete
                </CardTitle>
                <CardDescription>
                  Review your results and download the classified candidates
                </CardDescription>
              </CardHeader>
              <CardContent>
                <div className="space-y-6">
                  {/* Summary Stats */}
                  <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
                    <div className="rounded-lg bg-slate-50 p-4 dark:bg-slate-800">
                      <p className="text-sm text-slate-600 dark:text-slate-400">Total Candidates</p>
                      <p className="text-2xl font-bold">{jobData.total_candidates || 0}</p>
                    </div>
                    {jobData.tier_distribution &&
                      Object.entries(jobData.tier_distribution)
                        .sort(([tierA], [tierB]) => {
                          // Sort by tier number: tier_1, tier_2, tier_3, tier_4
                          const numA = parseInt(tierA.replace("tier_", ""));
                          const numB = parseInt(tierB.replace("tier_", ""));
                          return numA - numB;
                        })
                        .map(([tier, count]) => (
                          <div key={tier} className={`rounded-lg p-4 ${getTierColor(tier)}`}>
                            <p className="text-sm opacity-80">
                              {tier.replace("_", " ").toUpperCase()}
                            </p>
                            <p className="text-2xl font-bold">{String(count)}</p>
                          </div>
                        ))}
                  </div>

                  {/* Actions */}
                  <div className="flex gap-4">
                    <Button onClick={handleDownload} className="flex-1">
                      Download Results CSV
                    </Button>
                    <Button onClick={handleReset} variant="outline">
                      New Classification
                    </Button>
                  </div>
                </div>
              </CardContent>
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
