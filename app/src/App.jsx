import { useState, useRef, useEffect } from 'react'
import { useEnrichment } from './useEnrichment'
import SheetManager from './SheetManager' // Import new component
import './index.css'

function App() {
  const [activeView, setActiveView] = useState('sheets') // Default to Sheets for now
  const [file, setFile] = useState(null)

  // ... existing state ...
  const [columns, setColumns] = useState([])
  const [selectedColumns, setSelectedColumns] = useState([])
  const [isProcessing, setIsProcessing] = useState(false)
  const [progress, setProgress] = useState(0)
  const [stats, setStats] = useState({ total: 0, business: 0 })
  const [results, setResults] = useState([])
  const [apifyToken, setApifyToken] = useState('YOUR_APIFY_TOKEN') // Replace with your token
  const [geminiKey, setGeminiKey] = useState('YOUR_GEMINI_API_KEY')
  const [isEnriching, setIsEnriching] = useState(false)
  const [enrichProgress, setEnrichProgress] = useState(0)
  const [testMode, setTestMode] = useState(true)

  const { enrichBatch } = useEnrichment()

  const handleEnrich = async () => {
    if (!apifyToken || !geminiKey) return alert("Please provide API Keys")

    setIsEnriching(true)
    setEnrichProgress(0)

    const recordsToProcess = testMode ? results.slice(0, 5) : results

    const enriched = await enrichBatch(
      recordsToProcess,
      apifyToken,
      geminiKey,
      5,
      (processed, total) => {
        setEnrichProgress(Math.round((processed / total) * 100))
      }
    )

    setResults(prev => {
      if (testMode) return enriched
      return enriched
    })

    // Explicitly add 'website_url' to available columns if missing
    setColumns(prev => {
      if (!prev.includes('website_url')) return [...prev, 'website_url']
      return prev
    })

    // Add 'website_url' to selected columns and ensure it's selected
    setSelectedColumns(prev => {
      if (!prev.includes('website_url')) return [...prev, 'website_url']
      return prev
    })

    setIsEnriching(false)
    alert("Enrichment Complete! 'website_url' column added.")
  }

  const fileInputRef = useRef(null)

  const handleFileChange = (e) => {
    const selectedFile = e.target.files[0]
    if (selectedFile) {
      setFile(selectedFile)
      extractColumns(selectedFile)
    }
  }

  const extractColumns = (file) => {
    const reader = new FileReader()
    reader.onload = (e) => {
      const text = e.target.result
      try {
        // More robust: find the first { and its matching } or just the first object-like structure
        const firstBrace = text.indexOf('{')
        const lastBrace = text.indexOf('}', firstBrace)

        if (firstBrace !== -1 && lastBrace !== -1) {
          const firstObjStr = text.substring(firstBrace, lastBrace + 1)
          const firstObj = JSON.parse(firstObjStr)
          const keys = Object.keys(firstObj)
          setColumns(keys)
          setSelectedColumns(keys)
        } else {
          // Fallback: try parsing the whole slice in case it's small and not an array
          const content = JSON.parse(text)
          const keys = Array.isArray(content) ? Object.keys(content[0]) : Object.keys(content)
          setColumns(keys)
          setSelectedColumns(keys)
        }
      } catch (err) {
        console.warn("Column extraction failed, will retry with full file on process.", err)
      }
    }
    // Read only first part to get keys
    reader.readAsText(file.slice(0, 1024 * 10))
  }

  const processFile = () => {
    setIsProcessing(true)
    setProgress(0)

    const reader = new FileReader()
    reader.onload = (e) => {
      try {
        const data = JSON.parse(e.target.result)
        const businessAccounts = data.filter(item => item.isBusinessAccount === true)

        setStats({
          total: data.length,
          business: businessAccounts.length
        })
        setResults(businessAccounts)
        setProgress(100)
        setIsProcessing(false)
      } catch (err) {
        alert("Error processing file")
        setIsProcessing(false)
      }
    }

    // For very large files, this would be in a worker, but let's implement the basic flow first
    reader.readAsText(file)
  }

  const downloadCSV = () => {
    if (results.length === 0) return

    // Ensure website_url is included if it exists in the data, even if not in selectedColumns
    let currentColumns = [...selectedColumns]
    const firstRow = results[0]
    if (firstRow && 'website_url' in firstRow && !currentColumns.includes('website_url')) {
      currentColumns.push('website_url')
    }

    const header = currentColumns.join(',')
    const rows = results.map(row => {
      return currentColumns.map(col => {
        const val = row[col] === null || row[col] === undefined ? '' : row[col]
        const escaped = ('' + val).replace(/"/g, '""')
        return `"${escaped}"`
      }).join(',')
    })

    const csvContent = [header, ...rows].join('\n')
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.setAttribute('href', url)
    link.setAttribute('download', 'instagram_business_leads.csv')
    link.style.visibility = 'hidden'
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
  }

  const toggleColumn = (col) => {
    setSelectedColumns(prev =>
      prev.includes(col) ? prev.filter(c => c !== col) : [...prev, col]
    )
  }

  return (
    <div className="app-container">
      <header className="header fade-in">
        <h1>LeadsFilter Pro</h1>
        <div className="view-toggle">
          <button
            className={`btn ${activeView === 'sheets' ? 'active' : 'outline'}`}
            onClick={() => setActiveView('sheets')}
          >
            Pipeline Manager
          </button>
          <button
            className={`btn ${activeView === 'files' ? 'active' : 'outline'}`}
            onClick={() => setActiveView('files')}
          >
            File Tool
          </button>
        </div>
      </header>

      {activeView === 'sheets' ? (
        <main className="card fade-in">
          <SheetManager />
        </main>
      ) : (
        <main className="card fade-in" style={{ animationDelay: '0.2s' }}>
          {!file ? (
            <div className="upload-zone" onClick={() => fileInputRef.current.click()}>
              <h3>Drop your followers.json here</h3>
              <p>or click to browse from your computer</p>
              <input
                type="file"
                ref={fileInputRef}
                style={{ display: 'none' }}
                accept=".json"
                onChange={handleFileChange}
              />
            </div>
          ) : (
            <div className="setup-zone">
              <div className="stats">
                <div className="stat-item">
                  <span className="stat-label">Selected File</span>
                  <span className="stat-value" style={{ fontSize: '1.2rem' }}>{file.name}</span>
                </div>
                {results.length > 0 && (
                  <>
                    <div className="stat-item">
                      <span className="stat-label">Total Records</span>
                      <span className="stat-value">{stats.total}</span>
                    </div>
                    <div className="stat-item">
                      <span className="stat-label">Business Found</span>
                      <span className="stat-value">{stats.business}</span>
                    </div>
                  </>
                )}
              </div>

              {columns.length > 0 && !isProcessing && results.length === 0 && (
                <div className="fade-in">
                  <h3>Select Columns to Include</h3>
                  <div className="column-grid">
                    {columns.map(col => (
                      <label key={col} className="column-item">
                        <input
                          type="checkbox"
                          checked={selectedColumns.includes(col)}
                          onChange={() => toggleColumn(col)}
                        />
                        {col}
                      </label>
                    ))}
                  </div>
                  <button className="btn" onClick={processFile}>
                    Extract Business Accounts
                  </button>
                </div>
              )}

              {isProcessing && (
                <div className="processing-zone">
                  <p>Filtering business accounts...</p>
                  <div className="progress-container">
                    <div className="progress-bar" style={{ width: `${progress}%` }}></div>
                  </div>
                </div>
              )}

              {/* Results & Actions Area */}
              {results.length > 0 && !isProcessing && (
                <div className="setup-zone">
                  {/* Enrichment Panel */}
                  <div className="config-panel fade-in">
                    <h3>Enrichment Settings</h3>
                    <div className="config-group">
                      <label>Apify API Token</label>
                      <input
                        className="config-input"
                        type="password"
                        value={apifyToken}
                        onChange={e => setApifyToken(e.target.value)}
                      />
                    </div>
                    <div className="config-group">
                      <label>Gemini API Key</label>
                      <input
                        className="config-input"
                        type="password"
                        value={geminiKey}
                        onChange={e => setGeminiKey(e.target.value)}
                      />
                    </div>
                    <div className="config-group">
                      <label style={{ display: 'flex', alignItems: 'center' }}>
                        <input
                          type="checkbox"
                          checked={testMode}
                          onChange={e => setTestMode(e.target.checked)}
                          style={{ marginRight: '10px', width: '20px', height: '20px' }}
                        />
                        Test Mode (Process only 5 records)
                      </label>
                    </div>
                    <button
                      className="btn"
                      onClick={handleEnrich}
                      disabled={isEnriching}
                      style={{ background: isEnriching ? '#555' : 'var(--primary-gradient)' }}
                    >
                      {isEnriching ? `Processing... ${enrichProgress}%` : 'Enrich with Websites'}
                    </button>
                  </div>

                  {/* Data Preview Table */}
                  <div className="data-table-container fade-in">
                    <table className="data-table">
                      <thead>
                        <tr>
                          {selectedColumns.slice(0, 6).map(col => <th key={col}>{col}</th>)}
                        </tr>
                      </thead>
                      <tbody>
                        {results.slice(0, 10).map((row, i) => (
                          <tr key={i}>
                            {selectedColumns.slice(0, 6).map(col => (
                              <td key={col} className={col === 'website_url' ? 'link-cell' : ''}>
                                {col === 'website_url' && row[col] ? (
                                  <a href={row[col]} target="_blank" rel="noreferrer">
                                    {row[col]}
                                  </a>
                                ) : (
                                  typeof row[col] === 'boolean' ? row[col].toString() : (row[col] || '-')
                                )}
                              </td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    <p style={{ textAlign: 'center', marginTop: '1rem', color: 'var(--text-dim)', fontSize: '0.9rem' }}>
                      Showing preview of first 10 rows
                    </p>
                  </div>

                  <div className="fade-in" style={{ marginTop: '2rem' }}>
                    <button className="btn" onClick={downloadCSV}>
                      Download CSV ({results.length} records)
                    </button>
                    <button
                      className="btn"
                      style={{ background: 'transparent', border: '1px solid var(--border)', marginTop: '1rem', color: 'var(--text-dim)' }}
                      onClick={() => {
                        setFile(null)
                        setResults([])
                        setStats({ total: 0, business: 0 })
                      }}
                    >
                      Process New File
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}
        </main>
      )}
    </div>
  )
}

export default App
