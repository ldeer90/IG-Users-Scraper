import { useState, useEffect, useRef } from 'react';
import axios from 'axios';

const API_URL = 'http://localhost:8000/api';

function SheetManager() {
    const [tabs, setTabs] = useState([]);
    const [isLoading, setIsLoading] = useState(true);
    const [runningTasks, setRunningTasks] = useState({});
    const [logs, setLogs] = useState([]);
    const [limit, setLimit] = useState(100);
    const logRef = useRef(null);

    useEffect(() => {
        fetchDashboard();

        // Connect to SSE for Logs
        const sse = new EventSource(`${API_URL}/logs`);
        sse.onmessage = (event) => {
            setLogs(prev => [...prev.slice(-99), event.data]);

            // Auto-refresh dashboard when a task completes
            if (event.data.includes('Complete') || event.data.includes('STOPPED')) {
                setTimeout(() => fetchDashboard(), 1000);
            }
        };

        return () => {
            sse.close();
        }
    }, []);

    // Auto-scroll log window when new logs arrive
    useEffect(() => {
        if (logRef.current) {
            logRef.current.scrollTop = logRef.current.scrollHeight;
        }
    }, [logs]);


    const fetchDashboard = async () => {
        try {
            const res = await axios.get(`${API_URL}/dashboard`);
            setTabs(res.data);
        } catch (err) {
            console.error("Failed to load dashboard", err);
            // alert("Failed to connect to backend server. Make sure processes are running.");
        } finally {
            setIsLoading(false);
        }
    };

    const handleCreateTab = async () => {
        const name = prompt("Enter name for new Prospecting Tab:");
        if (!name) return;

        try {
            await axios.post(`${API_URL}/tabs/create`, { tab_name: name });
            alert(`Tab '${name}' created!`);
            fetchDashboard();
        } catch (err) {
            console.error(err);
            alert("Failed to create tab. Check if it already exists.");
        }
    };

    const handleHide = async (name) => {
        try {
            await axios.post(`${API_URL}/tabs/hide`, { name });
            fetchDashboard();
        } catch (err) {
            console.error(err);
        }
    };

    const handleRun = async (tabName, stage) => {
        const taskKey = `${tabName}-${stage}`;
        setRunningTasks(prev => ({ ...prev, [taskKey]: true }));

        try {
            await axios.post(`${API_URL}/run/${stage}`, {
                tab_name: tabName,
                stage: stage,
                limit: parseInt(limit) || 100
            });
            // alert(`Started ${stage} for ${tabName}. It will run in the background.`);
        } catch (err) {
            console.error(err);
            alert(`Failed to start ${stage}`);
        } finally {
            // Keep running state for a bit or until refresh? 
            // Ideally backend streaming updates status. For MVP, just toggle back after 2s.
            setTimeout(() => {
                setRunningTasks(prev => {
                    const newState = { ...prev };
                    delete newState[taskKey];
                    return newState;
                });
            }, 2000);
        }
    };

    if (isLoading) return <div className="card fade-in" style={{ padding: '40px', textAlign: 'center' }}>Loading Pipeline Data...</div>;

    const visibleTabs = tabs.filter(t => !t.is_hidden);
    const hiddenCount = tabs.length - visibleTabs.length;

    return (
        <div className="sheet-manager fade-in" style={{ maxWidth: '1400px', margin: '0 auto', padding: '20px' }}>
            {/* Header Bar */}
            <div style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                marginBottom: '20px',
                padding: '15px 20px',
                background: 'linear-gradient(135deg, #1a1a2e 0%, #16213e 100%)',
                borderRadius: '12px',
                border: '1px solid #30363d'
            }}>
                <h2 style={{ margin: 0, fontSize: '1.5rem', color: '#fff' }}>📊 Pipeline Dashboard</h2>
                <div style={{ display: 'flex', gap: '12px', alignItems: 'center' }}>
                    <button
                        onClick={handleCreateTab}
                        style={{
                            background: 'linear-gradient(135deg, #238636 0%, #2ea043 100%)',
                            border: 'none',
                            padding: '8px 16px',
                            borderRadius: '8px',
                            color: '#fff',
                            fontWeight: '600',
                            cursor: 'pointer',
                            fontSize: '0.85rem'
                        }}
                    >
                        ➕ New Pipeline
                    </button>
                    <button
                        onClick={async () => {
                            try { await axios.post(`${API_URL}/stop`); } catch (err) { console.error(err); }
                        }}
                        style={{
                            background: 'linear-gradient(135deg, #da3633 0%, #f85149 100%)',
                            border: 'none',
                            padding: '8px 16px',
                            borderRadius: '8px',
                            color: '#fff',
                            fontWeight: '600',
                            cursor: 'pointer',
                            fontSize: '0.85rem'
                        }}
                    >
                        🛑 Stop
                    </button>
                    <div style={{
                        display: 'flex',
                        alignItems: 'center',
                        gap: '8px',
                        background: '#21262d',
                        padding: '6px 12px',
                        borderRadius: '8px',
                        border: '1px solid #30363d'
                    }}>
                        <span style={{ fontSize: '0.85rem', color: '#8b949e' }}>Batch:</span>
                        <input
                            type="number"
                            value={limit}
                            onChange={e => setLimit(e.target.value)}
                            style={{
                                padding: '4px 8px',
                                borderRadius: '4px',
                                border: '1px solid #444',
                                background: '#0d1117',
                                color: '#fff',
                                width: '60px',
                                fontSize: '0.85rem'
                            }}
                        />
                    </div>
                    <button
                        onClick={fetchDashboard}
                        style={{
                            background: '#21262d',
                            border: '1px solid #30363d',
                            padding: '8px 16px',
                            borderRadius: '8px',
                            color: '#8b949e',
                            cursor: 'pointer',
                            fontSize: '0.85rem'
                        }}
                    >
                        🔄 Refresh
                    </button>
                </div>
            </div>

            {/* Log Window */}
            <div ref={logRef} style={{
                background: '#0d1117',
                border: '1px solid #30363d',
                borderRadius: '12px',
                padding: '12px 16px',
                marginBottom: '20px',
                height: '140px',
                overflowY: 'auto',
                fontFamily: "'Fira Code', 'Consolas', monospace",
                fontSize: '0.8rem',
                color: '#c9d1d9'
            }}>
                <div style={{ color: '#58a6ff', marginBottom: '8px', fontWeight: '600' }}>
                    📋 Live Logs
                </div>
                {logs.length === 0 ? (
                    <div style={{ color: '#484f58', fontStyle: 'italic' }}>Waiting for activity...</div>
                ) : (
                    logs.map((log, i) => (
                        <div key={i} style={{
                            padding: '2px 0',
                            borderLeft: '2px solid #30363d',
                            paddingLeft: '10px',
                            marginBottom: '2px'
                        }}>{log}</div>
                    ))
                )}
            </div>

            {/* Split tabs into Source (Usernames) and Qualified */}
            {(() => {
                const sourceTabs = visibleTabs.filter(t => !t.name.includes(' - Qualified'));
                const qualifiedTabs = visibleTabs.filter(t => t.name.includes(' - Qualified'));

                return (
                    <>
                        {/* SECTION 1: Source Pipelines */}
                        <div style={{ marginBottom: '30px' }}>
                            <h3 style={{
                                color: '#58a6ff',
                                fontSize: '1.1rem',
                                marginBottom: '12px',
                                display: 'flex',
                                alignItems: 'center',
                                gap: '8px'
                            }}>
                                📥 Source Pipelines
                                <span style={{ fontSize: '0.8rem', color: '#8b949e', fontWeight: 'normal' }}>
                                    (Enrich → Qualify)
                                </span>
                            </h3>
                            <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                                <thead>
                                    <tr style={{ background: 'rgba(255,255,255,0.05)' }}>
                                        <th style={{ padding: '12px', textAlign: 'left', color: '#8b949e' }}>Pipeline</th>
                                        <th style={{ padding: '12px', textAlign: 'center', color: '#8b949e' }}>Usernames</th>
                                        <th style={{ padding: '12px', textAlign: 'center', color: '#8b949e' }}>Enriched</th>
                                        <th style={{ padding: '12px', textAlign: 'center', color: '#8b949e' }}>Qualified</th>
                                        <th style={{ padding: '12px', textAlign: 'center', color: '#8b949e' }}>Conversion</th>
                                        <th style={{ padding: '12px', textAlign: 'right', color: '#8b949e' }}>Actions</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {sourceTabs.map(tab => {
                                        // Calculate conversion rates
                                        const enrichRate = tab.total_leads > 0
                                            ? ((tab.enriched_count / tab.total_leads) * 100).toFixed(1)
                                            : 0;
                                        const qualifyRate = tab.enriched_count > 0
                                            ? ((tab.qualified_count / tab.enriched_count) * 100).toFixed(1)
                                            : 0;
                                        const overallRate = tab.total_leads > 0
                                            ? ((tab.qualified_count / tab.total_leads) * 100).toFixed(1)
                                            : 0;

                                        return (
                                            <tr key={tab.name} style={{ borderBottom: '1px solid #21262d' }}>
                                                <td style={{ padding: '12px', fontWeight: 600 }}>{tab.name}</td>
                                                <td style={{ padding: '12px', textAlign: 'center' }}>{tab.total_leads}</td>
                                                <td style={{ padding: '12px', textAlign: 'center' }}>
                                                    <span style={{
                                                        padding: '4px 10px',
                                                        borderRadius: '12px',
                                                        fontSize: '0.85rem',
                                                        background: tab.enriched_count > 0 ? 'rgba(31, 111, 235, 0.2)' : 'rgba(255,255,255,0.05)',
                                                        color: tab.enriched_count > 0 ? '#58a6ff' : '#8b949e'
                                                    }}>
                                                        {tab.enriched_count} ({enrichRate}%)
                                                    </span>
                                                </td>
                                                <td style={{ padding: '12px', textAlign: 'center' }}>
                                                    <span style={{
                                                        padding: '4px 10px',
                                                        borderRadius: '12px',
                                                        fontSize: '0.85rem',
                                                        background: tab.qualified_count > 0 ? 'rgba(137, 87, 229, 0.2)' : 'rgba(255,255,255,0.05)',
                                                        color: tab.qualified_count > 0 ? '#a78bfa' : '#8b949e'
                                                    }}>
                                                        {tab.qualified_count > 0 ? `${tab.qualified_count} (${qualifyRate}%)` : '—'}
                                                    </span>
                                                </td>
                                                <td style={{ padding: '12px', textAlign: 'center' }}>
                                                    <span style={{
                                                        padding: '6px 12px',
                                                        borderRadius: '12px',
                                                        fontSize: '0.9rem',
                                                        fontWeight: '600',
                                                        background: parseFloat(overallRate) > 10 ? 'rgba(46, 160, 67, 0.2)' :
                                                            parseFloat(overallRate) > 0 ? 'rgba(210, 153, 34, 0.2)' : 'rgba(255,255,255,0.05)',
                                                        color: parseFloat(overallRate) > 10 ? '#3fb950' :
                                                            parseFloat(overallRate) > 0 ? '#d29922' : '#8b949e'
                                                    }}>
                                                        {parseFloat(overallRate) > 0 ? `${overallRate}%` : '—'}
                                                    </span>
                                                </td>
                                                <td style={{ padding: '12px', textAlign: 'right' }}>
                                                    <div style={{ display: 'flex', gap: '8px', justifyContent: 'flex-end' }}>
                                                        <button
                                                            disabled={runningTasks[`${tab.name}-enrich`]}
                                                            onClick={() => handleRun(tab.name, 'enrich')}
                                                            style={{
                                                                background: runningTasks[`${tab.name}-enrich`] ? '#484f58' : 'linear-gradient(135deg, #1f6feb, #388bfd)',
                                                                border: 'none',
                                                                padding: '8px 16px',
                                                                borderRadius: '8px',
                                                                color: '#fff',
                                                                fontSize: '0.85rem',
                                                                fontWeight: '500',
                                                                cursor: runningTasks[`${tab.name}-enrich`] ? 'not-allowed' : 'pointer'
                                                            }}
                                                        >
                                                            {runningTasks[`${tab.name}-enrich`] ? '⏳ Enriching...' : '🔍 Enrich'}
                                                        </button>
                                                        <button
                                                            disabled={runningTasks[`${tab.name}-qualify`]}
                                                            onClick={() => handleRun(tab.name, 'qualify')}
                                                            style={{
                                                                background: runningTasks[`${tab.name}-qualify`] ? '#484f58' : 'linear-gradient(135deg, #8957e5, #a371f7)',
                                                                border: 'none',
                                                                padding: '8px 16px',
                                                                borderRadius: '8px',
                                                                color: '#fff',
                                                                fontSize: '0.85rem',
                                                                fontWeight: '500',
                                                                cursor: runningTasks[`${tab.name}-qualify`] ? 'not-allowed' : 'pointer'
                                                            }}
                                                        >
                                                            {runningTasks[`${tab.name}-qualify`] ? '⏳ Qualifying...' : '🤖 Qualify'}
                                                        </button>
                                                        <button
                                                            disabled={runningTasks[`${tab.name}-process-all`]}
                                                            onClick={() => handleRun(tab.name, 'process-all')}
                                                            style={{
                                                                background: runningTasks[`${tab.name}-process-all`] ? '#484f58' : 'linear-gradient(135deg, #238636, #2ea043)',
                                                                border: 'none',
                                                                padding: '8px 16px',
                                                                borderRadius: '8px',
                                                                color: '#fff',
                                                                fontSize: '0.85rem',
                                                                fontWeight: '500',
                                                                cursor: runningTasks[`${tab.name}-process-all`] ? 'not-allowed' : 'pointer'
                                                            }}
                                                        >
                                                            {runningTasks[`${tab.name}-process-all`] ? '⏳ Processing...' : '🚀 Process All'}
                                                        </button>
                                                        <button
                                                            onClick={() => handleHide(tab.name)}
                                                            style={{
                                                                background: 'transparent',
                                                                border: '1px solid #30363d',
                                                                padding: '8px 12px',
                                                                borderRadius: '8px',
                                                                color: '#6e7681',
                                                                fontSize: '0.85rem',
                                                                cursor: 'pointer'
                                                            }}
                                                        >
                                                            Hide
                                                        </button>
                                                    </div>
                                                </td>
                                            </tr>
                                        );
                                    })}
                                </tbody>
                            </table>
                        </div>

                        {/* SECTION 2: Qualified Leads */}
                        {qualifiedTabs.length > 0 && (
                            <div>
                                <h3 style={{
                                    color: '#238636',
                                    fontSize: '1.1rem',
                                    marginBottom: '12px',
                                    display: 'flex',
                                    alignItems: 'center',
                                    gap: '8px'
                                }}>
                                    ✅ Qualified Leads
                                    <span style={{ fontSize: '0.8rem', color: '#8b949e', fontWeight: 'normal' }}>
                                        (Ready to Verify)
                                    </span>
                                </h3>
                                <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                                    <thead>
                                        <tr style={{ background: 'rgba(255,255,255,0.05)' }}>
                                            <th style={{ padding: '12px', textAlign: 'left', color: '#8b949e' }}>Qualified Tab</th>
                                            <th style={{ padding: '12px', textAlign: 'center', color: '#8b949e' }}>Total Leads</th>
                                            <th style={{ padding: '12px', textAlign: 'center', color: '#8b949e' }}>Verified</th>
                                            <th style={{ padding: '12px', textAlign: 'right', color: '#8b949e' }}>Actions</th>
                                        </tr>
                                    </thead>
                                    <tbody>
                                        {qualifiedTabs.map(tab => (
                                            <tr key={tab.name} style={{ borderBottom: '1px solid #21262d' }}>
                                                <td style={{ padding: '12px', fontWeight: 600 }}>{tab.name}</td>
                                                <td style={{ padding: '12px', textAlign: 'center' }}>{tab.total_leads}</td>
                                                <td style={{ padding: '12px', textAlign: 'center' }}>
                                                    <span style={{
                                                        padding: '4px 10px',
                                                        borderRadius: '12px',
                                                        fontSize: '0.85rem',
                                                        background: tab.verified_count > 0 ? 'rgba(35, 134, 54, 0.2)' : 'rgba(255,255,255,0.05)',
                                                        color: tab.verified_count > 0 ? '#3fb950' : '#8b949e'
                                                    }}>
                                                        {tab.verified_count > 0 ? `${tab.verified_count} / ${tab.total_leads}` : '—'}
                                                    </span>
                                                </td>
                                                <td style={{ padding: '12px', textAlign: 'right' }}>
                                                    <button
                                                        disabled={runningTasks[`${tab.name}-verify`]}
                                                        onClick={() => handleRun(tab.name, 'verify')}
                                                        style={{
                                                            background: runningTasks[`${tab.name}-verify`] ? '#484f58' : 'linear-gradient(135deg, #238636, #2ea043)',
                                                            border: 'none',
                                                            padding: '8px 16px',
                                                            borderRadius: '8px',
                                                            color: '#fff',
                                                            fontSize: '0.85rem',
                                                            fontWeight: '500',
                                                            cursor: runningTasks[`${tab.name}-verify`] ? 'not-allowed' : 'pointer'
                                                        }}
                                                    >
                                                        {runningTasks[`${tab.name}-verify`] ? '⏳ Verifying...' : '🌐 Verify Websites'}
                                                    </button>
                                                </td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            </div>
                        )}
                    </>
                );
            })()}

            {hiddenCount > 0 && (
                <div style={{ marginTop: '20px', color: '#6e7681', fontSize: '0.85rem' }}>
                    💡 {hiddenCount} tab(s) hidden. Edit config.json to restore.
                </div>
            )}
        </div>
    );
}

export default SheetManager;

