import { GoogleGenerativeAI } from "@google/generative-ai";

export const useEnrichment = () => {
    const enrichBatch = async (leads, apifyToken, geminiKey, batchSize = 5, onProgress) => {
        console.log("Starting Enrichment Batch...", leads);
        const genAI = new GoogleGenerativeAI(geminiKey);
        // Use user-requested model
        const model = genAI.getGenerativeModel({ model: "gemini-2.0-flash-lite" });

        // Helper for Apify
        const runApifySearch = async (queries) => {
            console.log("Running Apify for queries:", queries);
            const runInput = {
                queries: queries.join('\n'),
                resultsPerPage: 5,
                maxPagesPerQuery: 1,
                countryCode: "au",
            };

            // Start the Actor
            const startRes = await fetch(`https://api.apify.com/v2/acts/nFJndFXA5zjCTuudP/runs?token=${apifyToken}`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(runInput)
            });

            if (!startRes.ok) {
                const err = await startRes.text();
                console.error("Apify Start Failed", err);
                throw new Error("Failed to start Apify actor");
            }

            const runData = await startRes.json();
            const runId = runData.data.id;
            const datasetId = runData.data.defaultDatasetId;
            console.log(`Apify Run Started: ${runId}, Dataset: ${datasetId}`);

            // Poll for completion
            while (true) {
                await new Promise(r => setTimeout(r, 2000)); // Poll every 2s
                const statusRes = await fetch(`https://api.apify.com/v2/actor-runs/${runId}?token=${apifyToken}`);
                const statusData = await statusRes.json();
                console.log("Apify Status:", statusData.data.status);

                if (statusData.data.status === 'SUCCEEDED') break;
                if (statusData.data.status === 'FAILED') throw new Error("Apify run failed");
            }

            // Fetch Results
            const resultsRes = await fetch(`https://api.apify.com/v2/datasets/${datasetId}/items?token=${apifyToken}`);
            const items = await resultsRes.json();
            console.log("Raw Apify Results:", items);

            // Map results back to queries - Normalize keys
            const resultsMap = {};
            items.forEach(item => {
                if (item.searchQuery && item.searchQuery.term) {
                    // Normalize: Trim and Lowercase for robust matching
                    const key = item.searchQuery.term.trim().toLowerCase();
                    resultsMap[key] = item.organicResults || [];
                }
            });
            console.log("Normalized Results Map:", resultsMap);
            return resultsMap;
        };

        // Helper for Gemini
        const evaluateUrl = async (lead, searchResults) => {
            if (!searchResults || searchResults.length === 0) {
                console.log(`No search results for ${lead.username}`);
                return null;
            }

            const searchContext = searchResults.slice(0, 3).map((res, idx) =>
                `${idx + 1}. ${res.title} (${res.url})\n   ${res.description}`
            ).join('\n');

            const prompt = `
      Find the official business website for this Instagram profile.
      
      PROFILE:
      User: ${lead.username}
      Name: ${lead.fullName}
      Bio: ${lead.biography}
      
      SEARCH RESULTS:
      ${searchContext}
      
      Return ONLY the official URL. If none found, return "None".
      `;

            try {
                const result = await model.generateContent(prompt);
                const response = await result.response;
                const text = response.text().trim();
                console.log(`Gemini Decision for ${lead.username}: ${text}`);
                return text.toLowerCase() === 'none' ? null : text;
            } catch (e) {
                console.warn("Gemini Flash failed, trying Pro...", e);
                try {
                    // Fallback to Pro
                    const modelPro = genAI.getGenerativeModel({ model: "gemini-pro" });
                    const result = await modelPro.generateContent(prompt);
                    const response = await result.response;
                    const text = response.text().trim();
                    console.log(`Gemini Pro Decision for ${lead.username}: ${text}`);
                    return text.toLowerCase() === 'none' ? null : text;
                } catch (e2) {
                    console.error("Gemini Pro also failed", e2);
                    return null;
                }
            }
        };

        // Main Batch Loop
        const enrichedResults = [];
        const total = leads.length;

        for (let i = 0; i < total; i += batchSize) {
            const batch = leads.slice(i, i + batchSize);
            // Prepare queries
            const queries = batch.map(l => `${l.username} ${l.fullName} official site`);

            try {
                const searchResultsMap = await runApifySearch(queries);

                // Evaluate in parallel for the batch
                const batchPromises = batch.map(async (lead, idx) => {
                    // Reconstruct the exact query string used
                    const queryRaw = queries[idx];
                    // Normalize to match the map key
                    const queryKey = queryRaw.trim().toLowerCase();

                    const results = searchResultsMap[queryKey];
                    console.log(`Evaluating Lead: ${lead.username}`, { queryKey, hasResults: !!results });

                    const url = await evaluateUrl(lead, results);
                    return { ...lead, website_url: url };
                });

                const batchEnriched = await Promise.all(batchPromises);
                enrichedResults.push(...batchEnriched);

                if (onProgress) onProgress(enrichedResults.length, total);

            } catch (err) {
                console.error("Batch failed", err);
                enrichedResults.push(...batch.map(l => ({ ...l, website_url: null })));
            }
        }

        return enrichedResults;
    };

    return { enrichBatch };
};
