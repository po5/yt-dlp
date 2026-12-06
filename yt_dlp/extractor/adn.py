import time

from .common import InfoExtractor
from ..networking.exceptions import HTTPError
from ..utils import (
    ExtractorError,
    float_or_none,
    int_or_none,
    join_nonempty,
    parse_iso8601,
    str_or_none,
    strip_or_none,
    unified_strdate,
    urlencode_postdata,
)
from ..utils.traversal import traverse_obj


class ADNBaseIE(InfoExtractor):
    IE_DESC = 'Animation Digital Network'
    _NETRC_MACHINE = 'animationdigitalnetwork'
    _ORIGIN = 'https://animationdigitalnetwork.com'
    _API_BASE_URL = 'https://gw.api.animationdigitalnetwork.com/'


class ADNIE(ADNBaseIE):
    _access_token = None
    _VALID_URL = r'https?://(?:www\.)?animationdigitalnetwork\.com/(?:(?P<lang>de)/)?video/[^/?#]+/(?P<id>\d+)'
    _TESTS = [{
        'url': 'https://animationdigitalnetwork.com/video/558-fruits-basket/9841-episode-1-a-ce-soir',
        'info_dict': {
            'id': '9841',
            'ext': 'mp4',
            'title': 'Fruits Basket - Episode 1',
            'series': 'Fruits Basket',
            'duration': 1436,
            'release_date': '20190405',
            'comment_count': int,
            'average_rating': float,
            'season_number': 1,
            'episode': 'À ce soir !',
            'episode_number': 1,
            'thumbnail': str,
            'season': 'Season 1',
        },
        'skip': 'Only available in French and German speaking Europe',
    }, {
        'url': 'https://animationdigitalnetwork.com/de/video/973-the-eminence-in-shadow/23550-folge-1',
        'info_dict': {
            'id': '23550',
            'ext': 'mp4',
            'episode_number': 1,
            'duration': 1421,
            'release_date': '20231004',
            'series': 'The Eminence in Shadow',
            'season_number': 2,
            'episode': str,
            'title': str,
            'thumbnail': str,
            'season': 'Season 2',
            'comment_count': int,
            'average_rating': float,
            'description': str,
        },
        # 'skip': 'Only available in French and German speaking Europe',
    }]

    def _perform_login(self, username, password):
        try:
            self._access_token = self._download_json(
                self._API_BASE_URL + 'authentication/login', None, 'Logging in',
                data=urlencode_postdata({
                    'password': password,
                    'rememberMe': False,
                    'source': 'Web',
                    'username': username,
                })).get('accessToken')
        except ExtractorError as e:
            message = None
            if isinstance(e.cause, HTTPError) and e.cause.status == 401:
                response = self._parse_json(e.cause.response.read(), None, fatal=False) or {}
                message = response.get('message') or response.get('code')
            else:
                message = str(e)
            self.report_warning(message or 'Unable to log in')

    def _real_extract(self, url):
        lang, video_id = self._match_valid_url(url).group('lang', 'id')
        headers = {
            'Origin': self._ORIGIN,
            'X-I18n-Platform': '1',
            'X-Source': 'Web',
            'X-Target-Distribution': lang or 'fr',
        }
        if self._access_token:
            headers.update({
                'Authorization': f'Bearer {self._access_token}',
                'X-Profile-ID': self._configuration_arg('profile_id', ['1'])[0],
            })
        player = self._download_json(
            f'{self._API_BASE_URL}player/v2/configuration/video/{video_id}', video_id,
            'Downloading player config JSON metadata', headers={
                **headers,
                'X-Accept-Audio-Codec': 'mp4a',
                'X-Accept-Segment-Format': 'ts',
                'X-Accept-Subtitle-Format': 'vtt',
                'X-Accept-Thumbnail-Format': 'm3u8',
                'X-Accept-Video-Codec': 'avc1',
                'X-Client-System': 'web',
            }, expected_status=(401, 402, 403))

        video = (self._download_json(
            self._API_BASE_URL + f'video/{video_id}', video_id,
            'Downloading additional video metadata', fatal=False, headers=headers) or {}).get('video') or {}

        if player.get('statusCode'):
            start_date = traverse_obj(video, ('releaseDate', {str}))
            if (parse_iso8601(start_date) or 0) > time.time():
                raise ExtractorError(f'This video is not available yet. Release date: {start_date}', expected=True)
            if player.get('code') == 'player.subscription-required':
                if self._access_token:
                    raise ExtractorError('This video requires a subscription for the selected account', expected=True)
                self.raise_login_required('This video requires a subscription', method='password')
            message = player.get('message') or player.get('code') or 'Unable to load ADN player configuration'
            if player.get('code') == 'player.video-not-available-in-distribution':
                self.raise_geo_restricted(msg=message)
            raise ExtractorError(message, expected=True)

        source = player['source']
        formats, subtitles = self._extract_m3u8_formats_and_subtitles(
            source['m3u8Url'], video_id, 'mp4', query=source.get('queryParams') or {},
            headers={'Origin': self._ORIGIN})
        if not formats:
            self.raise_no_formats('No playable streams found', expected=True, video_id=video_id)

        for locale, language in (('fr-FR', 'fr'), ('de-DE', 'de')):
            if locale in subtitles:
                subtitles.setdefault(language, []).extend(subtitles.pop(locale))
        # ADN's subtitle playlists use extensionless URLs.
        for tracks in subtitles.values():
            for track in tracks:
                track.update(ext='vtt', protocol='m3u8_native')

        metadata = player.get('videoMetadata') or {}
        show = video.get('show') or player.get('showMetadata') or {}
        return {
            'id': video_id,
            'title': video.get('title') or metadata.get('fullTitle') or metadata.get('title'),
            'description': strip_or_none(metadata.get('synopsis') or video.get('summary')),
            'thumbnail': metadata.get('thumbnailUrl') or video.get('image'),
            'formats': formats,
            'subtitles': subtitles,
            'http_headers': {'Origin': self._ORIGIN},
            'episode': metadata.get('title') or video.get('name'),
            'episode_number': int_or_none(video.get('shortNumber') or metadata.get('number')),
            'series': show.get('title'),
            'season_number': int_or_none(video.get('season') or metadata.get('season')),
            'duration': int_or_none(video.get('duration')),
            'release_date': unified_strdate(video.get('releaseDate')),
            'average_rating': float_or_none(video.get('rating')),
            'comment_count': int_or_none(video.get('commentsCount')),
        }


class ADNSeasonIE(ADNBaseIE):
    _VALID_URL = r'https?://(?:www\.)?animationdigitalnetwork\.com/(?:(?P<lang>de)/)?video/(?P<id>\d+)[^/?#]*/?(?:$|[#?])'
    _TESTS = [{
        'url': 'https://animationdigitalnetwork.com/video/911-tokyo-mew-mew-new',
        'playlist_mincount': 12,
        'info_dict': {
            'id': '911',
            'title': 'Tokyo Mew Mew New',
        },
        # 'skip': 'Only available in French end German speaking Europe',
    }]

    def _real_extract(self, url):
        lang, video_show_slug = self._match_valid_url(url).group('lang', 'id')
        headers = {'X-Target-Distribution': lang or 'fr'}
        show = self._download_json(
            f'{self._API_BASE_URL}show/{video_show_slug}/', video_show_slug,
            'Downloading show JSON metadata', headers=headers)['show']
        show_id = str(show['id'])
        episodes = self._download_json(
            f'{self._API_BASE_URL}video/show/{show_id}', video_show_slug,
            'Downloading episode list', headers=headers, query={
                'order': 'asc',
                'limit': '-1',
            })

        def entries():
            for episode_id in traverse_obj(episodes, ('videos', ..., 'id', {str_or_none})):
                yield self.url_result(join_nonempty(
                    'https://animationdigitalnetwork.com', lang, 'video',
                    video_show_slug, episode_id, delim='/'), ADNIE, episode_id)

        return self.playlist_result(entries(), show_id, show.get('title'))
