import { request } from './client';

export interface TelegramLinkResponse {
    link_url: string;
    token: string;
    expires_at: string;
}

export const telegramApi = {

    getLinkToken: (): Promise<TelegramLinkResponse> => {
        return request<TelegramLinkResponse>('/telegram/link-token', {
            method: 'POST',
        });
    },


    unlink: (): Promise<void> => {
        return request<void>('/telegram/unlink', {
            method: 'DELETE',
        });
    }
};