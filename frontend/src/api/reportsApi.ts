import { request } from './client';

export interface ReportResponse {
    id: number;
    submission_id: number;
    version_number: number;
    file_name: string;
    file_size_bytes: number;
    file_mime_type: string;
    file_sha256: string;
    uploaded_at: string;
}

export interface CommentResponse {
    id: number;
    submission_id: number;
    author_id: number;
    author_name: string;
    author_role: 'student' | 'teacher';
    text: string;
    created_at: string;
}

export interface StatusHistoryItem {
    id: number;
    submission_id: number;
    from_status: string;
    to_status: string;
    changed_by_id: number;
    changed_by_name: string;
    comment_text: string | null;
    created_at: string;
}

export interface SubmissionResponse {
    id: number;
    lab_work_id: number;
    lab_work_title: string;
    student_id: number;
    student_name: string;
    group_name: string;
    status: string;
    file_name: string | null;
    file_size_bytes: number | null;
    submitted_at: string | null;
    updated_at: string;
}

export const reportsApi = {
    uploadReport: async (submissionId: number, file: File) => {
        const formData = new FormData();
        formData.append('file', file);
        const token = localStorage.getItem('token');

        const response = await fetch(`http://localhost:8000/api/v1/submissions/${submissionId}/upload`, {
            method: 'POST',
            headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}) },
            body: formData,
        });

        if (!response.ok) {
            const error = await response.json().catch(() => ({}));
            throw new Error(error.detail || error.message || 'Ошибка загрузки файла');
        }
        return response.json();
    },

    getComments: (submissionId: number): Promise<CommentResponse[]> =>
        request(`/submissions/${submissionId}/comments`),

    addComment: (submissionId: number, text: string): Promise<CommentResponse> =>
        request(`/submissions/${submissionId}/comments`, {
            method: 'POST',
            body: JSON.stringify({ text })
        }),

    getDownloadUrl: (submissionId: number, versionId?: number): Promise<{ download_url: string }> => {
        const query = versionId ? `?version_id=${versionId}` : '';
        return request(`/submissions/${submissionId}/download-url${query}`);
    },

    getReports: (submissionId: number): Promise<{ total: number, items: ReportResponse[] }> =>
        request(`/submissions/${submissionId}/reports`),

    getStatusHistory: (submissionId: number): Promise<{ total: number, items: StatusHistoryItem[] }> =>
        request(`/submissions/${submissionId}/status-history`),

    getAllSubmissions: (labId?: number): Promise<SubmissionResponse[]> => {
        const query = labId ? `?lab_id=${labId}` : '';
        return request(`/submissions${query}`);
    }
};