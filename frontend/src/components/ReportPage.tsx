import React, { useState, useEffect } from 'react';
import { authService, UserInfo } from '../utils/authService';

const REPORTS_API_URL = process.env.REACT_APP_API_URL || 'http://localhost:8001';
const downloadError = 'Could not download the report. Try again later.';
const reportErrors: Partial<Record<number, string>> = {
  400: 'Check the start and end dates of the report.',
  403: 'Report access is unavailable for this account. Contact support.',
  409: 'The report has not been published yet. Choose another period or try again later.',
  503: 'The reporting service is temporarily unavailable. Try again later.',
};

const ReportPage: React.FC = () => {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [noSignals, setNoSignals] = useState(false);
  const [user, setUser] = useState<UserInfo | null>(null);
  const [checkingAuth, setCheckingAuth] = useState(true);
  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');

  useEffect(() => {
    checkAuthentication();
  }, []);

  const checkAuthentication = async () => {
    try {
      const userInfo = await authService.getCurrentUser();
      setUser(userInfo);
    } catch (err) {
      console.error('Error checking authentication:', err);
    } finally {
      setCheckingAuth(false);
    }
  };

  const handleLogin = async () => {
    setError(null);
    try {
      await authService.initiateLogin();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Login failed');
    }
  };

  const handleLogout = async () => {
    try {
      await authService.logout();
      setError(null);
      setNoSignals(false);
      setUser(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Logout failed');
    }
  };

  const downloadReport = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);
    setNoSignals(false);

    if (Boolean(startDate) !== Boolean(endDate)) {
      setError('Enter both dates or leave both blank.');
      return;
    }
    if (startDate > endDate) {
      setError('The end date must be on or after the start date.');
      return;
    }

    setLoading(true);
    try {
      const requestUrl = new URL(`${REPORTS_API_URL.replace(/\/$/, '')}/reports`);
      if (startDate && endDate) {
        // В форме последний день включён, а правая граница API исключается.
        const endExclusive = new Date(`${endDate}T00:00:00Z`);
        endExclusive.setUTCDate(endExclusive.getUTCDate() + 1);
        requestUrl.searchParams.set('from', startDate);
        requestUrl.searchParams.set('to', endExclusive.toISOString().slice(0, 10));
      }

      const report = await fetch(requestUrl, { credentials: 'include' });
      if (report.status === 204) {
        setNoSignals(true);
        return;
      }
      let response = report;
      if (report.ok) {
        const { download_url } = await report.json();
        response = await fetch(download_url, { credentials: 'include' });
      }
      if (response.status === 401) {
        setUser(null);
        setError('Your session has expired. Log in again to download a report.');
        return;
      }
      if (!response.ok) {
        setError(reportErrors[response.status] || downloadError);
        return;
      }

      const pdf = await response.blob();
      if (pdf.type !== 'application/pdf' || pdf.size === 0) {
        setError(downloadError);
        return;
      }

      const filename = response.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/i)?.[1];
      const objectUrl = URL.createObjectURL(pdf);
      const link = document.createElement('a');
      link.href = objectUrl;
      link.download = filename || 'prosthesis-report.pdf';
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
    } catch {
      setError(downloadError);
    } finally {
      setLoading(false);
    }
  };

  if (checkingAuth) {
    return (
      <div className="flex flex-col items-center justify-center min-h-screen bg-gray-100">
        <div className="text-xl">Loading...</div>
      </div>
    );
  }

  if (!user) {
    return (
      <div className="flex flex-col items-center justify-center min-h-screen bg-gray-100">
        <div className="p-8 bg-white rounded-lg shadow-md">
          <h1 className="text-2xl font-bold mb-6">BionicPRO Reports</h1>
          <p className="mb-4 text-gray-600">Please log in to access your reports</p>
          <button
            onClick={handleLogin}
            className="px-4 py-2 bg-blue-500 text-white rounded hover:bg-blue-600"
          >
            Login
          </button>
          {error && (
            <p role="alert" className="mt-4 p-4 bg-red-100 text-red-700 rounded">
              {error}
            </p>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-col items-center justify-center min-h-screen bg-gray-100 px-4 py-6">
      <div className="w-full max-w-lg p-6 sm:p-8 bg-white rounded-lg shadow-md">
        <div className="flex justify-between items-center mb-6">
          <h1 className="text-2xl font-bold">Usage Reports</h1>
          <button
            onClick={handleLogout}
            className="px-3 py-1 text-sm bg-gray-200 text-gray-700 rounded hover:bg-gray-300"
          >
            Logout
          </button>
        </div>

        <div className="mb-6 p-4 bg-gray-50 rounded">
          <p className="text-sm text-gray-600">Logged in as:</p>
          <p className="font-medium">{user.email || user.preferred_username || user.sub}</p>
          {user.name && <p className="text-sm text-gray-600">{user.name}</p>}
        </div>

        <form onSubmit={downloadReport} onChange={() => setNoSignals(false)} aria-busy={loading}>
          <fieldset disabled={loading} aria-describedby="report-period-hint">
            <legend className="font-medium">Report period</legend>
            <p id="report-period-hint" className="mt-1 mb-3 text-sm text-gray-600">
              Select the first and last day in UTC, or leave both blank for the latest published day.
            </p>
            <div className="grid gap-3 sm:grid-cols-2 mb-4">
              <label className="block text-sm text-gray-700">
                Start date
                <input
                  type="date"
                  value={startDate}
                  onChange={event => setStartDate(event.target.value)}
                  min="1970-01-01"
                  max="2149-06-06"
                  className="mt-1 block w-full rounded border border-gray-300 p-2"
                />
              </label>
              <label className="block text-sm text-gray-700">
                End date
                <input
                  type="date"
                  value={endDate}
                  onChange={event => setEndDate(event.target.value)}
                  min="1970-01-01"
                  max="2149-06-06"
                  className="mt-1 block w-full rounded border border-gray-300 p-2"
                />
              </label>
            </div>
            <button
              type="submit"
              className="w-full px-4 py-2 bg-blue-600 text-white rounded hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {loading ? 'Preparing PDF…' : 'Download PDF'}
            </button>
          </fieldset>
        </form>

        <div role="status">
          {noSignals && (
            <p className="mt-4 p-4 bg-gray-100 text-gray-700 rounded">
              No signals were recorded for this period.
            </p>
          )}
        </div>

        {error && (
          <p role="alert" className="mt-4 p-4 bg-red-100 text-red-700 rounded">
            {error}
          </p>
        )}
      </div>
    </div>
  );
};

export default ReportPage;
