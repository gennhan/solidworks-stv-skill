using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Web.Script.Serialization;

namespace CadStudio.SolidWorks.AddinHost
{
    /// <summary>Maintains machine-readable diagnostic evidence for Add-in lifecycle, UI, and events.</summary>
    internal sealed class HostDiagnostics
    {
        private readonly object syncRoot = new object();
        private readonly JavaScriptSerializer serializer = new JavaScriptSerializer();
        private readonly Dictionary<string, int> eventCounts = new Dictionary<string, int>(StringComparer.Ordinal);
        private readonly List<string> errors = new List<string>();
        private DateTime connectedAtUtc;
        private string solidWorksRevision = string.Empty;
        private bool connected;
        private bool callbackRegistered;
        private bool commandGroupReady;
        private bool taskPaneReady;
        private bool propertyManagerPageReady;

        /// <summary>Initialize diagnostic output file path.</summary>
        internal HostDiagnostics()
        {
            string root = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            DiagnosticDirectory = Path.Combine(root, "CAD Studio", "SolidWorksAddin");
            DiagnosticPath = Path.Combine(DiagnosticDirectory, "host-status.json");
        }

        /// <summary>Diagnostic output directory.</summary>
        internal string DiagnosticDirectory { get; }

        /// <summary>Diagnostic JSON file path.</summary>
        internal string DiagnosticPath { get; }

        /// <summary>Record successful connection and host revision.</summary>
        internal void MarkConnection(string revision, bool callbackReady)
        {
            lock (syncRoot)
            {
                connectedAtUtc = DateTime.UtcNow;
                solidWorksRevision = revision ?? string.Empty;
                connected = callbackReady;
                callbackRegistered = callbackReady;
                WriteUnsafe();
            }
        }

        /// <summary>Record UI subsystem status.</summary>
        internal void MarkUi(bool commandReady, bool taskPane, bool propertyPage)
        {
            lock (syncRoot)
            {
                commandGroupReady = commandReady;
                taskPaneReady = taskPane;
                propertyManagerPageReady = propertyPage;
                WriteUnsafe();
            }
        }

        /// <summary>Increment counter for the specified application event.</summary>
        internal void RecordEvent(string name)
        {
            lock (syncRoot)
            {
                int current;
                eventCounts.TryGetValue(name, out current);
                eventCounts[name] = current + 1;
                WriteUnsafe();
            }
        }

        /// <summary>Record a non-fatal error with bounded history length.</summary>
        internal void RecordError(string area, Exception exception)
        {
            lock (syncRoot)
            {
                errors.Add(string.Format("{0:o} [{1}] {2}", DateTime.UtcNow, area, exception));
                if (errors.Count > 20)
                {
                    errors.RemoveAt(0);
                }
                WriteUnsafe();
            }
        }

        /// <summary>Flush the current diagnostic evidence file.</summary>
        internal void Flush()
        {
            lock (syncRoot)
            {
                WriteUnsafe();
            }
        }

        /// <summary>Record disconnect/unload state.</summary>
        internal void MarkDisconnected()
        {
            lock (syncRoot)
            {
                connected = false;
                callbackRegistered = false;
                commandGroupReady = false;
                taskPaneReady = false;
                propertyManagerPageReady = false;
                WriteUnsafe();
            }
        }

        /// <summary>Atomically replace the diagnostic JSON file while holding the lock.</summary>
        private void WriteUnsafe()
        {
            Directory.CreateDirectory(DiagnosticDirectory);
            var payload = new Dictionary<string, object>
            {
                ["schemaVersion"] = "1.0",
                ["addinGuid"] = SwAddin.AddinGuid,
                ["status"] = connected ? "connected" : "disconnected",
                ["connectedAtUtc"] = connectedAtUtc == default(DateTime) ? null : connectedAtUtc.ToString("o"),
                ["lastUpdatedUtc"] = DateTime.UtcNow.ToString("o"),
                ["solidWorksRevision"] = solidWorksRevision,
                ["hostProcessId"] = Process.GetCurrentProcess().Id,
                ["hostProcessName"] = Process.GetCurrentProcess().ProcessName,
                ["callbackRegistered"] = callbackRegistered,
                ["commandGroupReady"] = commandGroupReady,
                ["taskPaneReady"] = taskPaneReady,
                ["propertyManagerPageReady"] = propertyManagerPageReady,
                ["eventCounts"] = new Dictionary<string, int>(eventCounts),
                ["errors"] = errors.ToArray(),
            };
            string json = serializer.Serialize(payload);
            string temporary = DiagnosticPath + ".tmp";
            File.WriteAllText(temporary, json, new UTF8Encoding(false));
            File.Copy(temporary, DiagnosticPath, true);
            File.Delete(temporary);
        }
    }
}
