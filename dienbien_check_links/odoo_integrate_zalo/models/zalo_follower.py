from odoo import models, fields, api
import requests, json
import time
import base64

class ZaloFollower(models.Model):
    _name = 'zalo.follower'
    _description = 'Zalo OA Follower'

    application_id = fields.Many2one('zalo.application', required=True)
    line_ids = fields.One2many(
        'zalo.follower.line',
        'zalo_follower',
        string='Followers'
    )

    def action_sync_followers(self):
        self.ensure_one()

        sync_all = self.env.context.get('sync_all', False)

        user_ids = self._fetch_all_follower_ids()

        if not sync_all:
            user_ids = self._get_new_user_ids(user_ids)

        if not user_ids:
            return

        profiles = self._fetch_profiles(user_ids)

        if sync_all:
            self._upsert_followers(profiles)
        else:
            self._create_followers(profiles)

    def _get_new_user_ids(self, user_ids):
        existing_ids = set(
            self.env['zalo.follower.line'].search([
                ('zalo_follower', '=', self.id)
            ]).mapped('user_id')
        )

        return [uid for uid in user_ids if uid not in existing_ids]

    def _fetch_all_follower_ids(self):
        access_token = self.application_id.access_token
        headers = {'access_token': access_token}

        offset = 0
        limit = 50
        user_ids = []

        while True:
            response = requests.get(
                "https://openapi.zalo.me/v2.0/oa/getfollowers",
                headers=headers,
                params={
                    "data": json.dumps({
                        "offset": offset,
                        "count": limit
                    })
                },
                timeout=10
            )

            result = response.json()

            if result.get('error') != 0:
                raise Exception(result.get('message'))

            followers = result.get('data', {}).get('followers', [])

            if not followers:
                break

            user_ids.extend([f.get('user_id') for f in followers])

            if len(followers) < limit:
                break

            offset += limit

        return user_ids

    def _fetch_profiles(self, user_ids):
        access_token = self.application_id.access_token
        headers = {'access_token': access_token}

        profiles = []

        for user_id in user_ids:
            response = requests.get(
                "https://openapi.zalo.me/v2.0/oa/getprofile",
                headers=headers,
                params={
                    "data": json.dumps({"user_id": user_id})
                },
                timeout=10
            )

            result = response.json()

            if result.get('error') != 0:
                continue

            data = result.get('data', {})

            avatar_binary = self._download_avatar(data.get('avatar'))

            profiles.append({
                'user_id': user_id,
                'display_name': data.get('display_name'),
                'avatar': avatar_binary,
                'avatar_url': data.get('avatar'),
            })

            time.sleep(0.2)  # tránh rate limit

        return profiles

    def _download_avatar(self, url):
        if not url:
            return False

        try:
            response = requests.get(url, timeout=10)
            if response.status_code == 200:
                return base64.b64encode(response.content)
        except Exception:
            return False

        return False

    def _upsert_followers(self, profiles):
        line_model = self.env['zalo.follower.line']

        existing_lines = line_model.search([
            ('zalo_follower', '=', self.id)
        ])

        existing_map = {l.user_id: l for l in existing_lines}

        create_vals = []

        for profile in profiles:
            user_id = profile['user_id']

            if user_id in existing_map:
                existing_map[user_id].write({
                    'display_name': profile['display_name'],
                    'avatar_url': profile['avatar_url'],
                })
            else:
                create_vals.append({
                    'zalo_follower': self.id,
                    'user_id': user_id,
                    'display_name': profile['display_name'],
                    'avatar_url': profile['avatar_url'],
                })

        if create_vals:
            line_model.create(create_vals)

    def _create_followers(self, profiles):
        vals = [{
            'zalo_follower': self.id,
            'user_id': p['user_id'],
            'display_name': p['display_name'],
            'avatar_url': p['avatar_url'],
        } for p in profiles]

        if vals:
            self.env['zalo.follower.line'].create(vals)

    def action_update_avatars(self):
        self.ensure_one()

        lines = self.env['zalo.follower.line'].search([
            ('zalo_follower', '=', self.id),
            ('avatar', '=', False),
            ('avatar_url', '!=', False)
        ], limit=80)

        for line in lines:
            avatar = self._download_avatar(line.avatar_url)
            if avatar:
                line.avatar = avatar

class ZaloFollowerLine(models.Model):
    _name = 'zalo.follower.line'
    _description = 'Zalo OA Follower Line'

    zalo_follower = fields.Many2one(
        comodel_name='zalo.follower',
        string='Zalo follower',
        required=False)
    user_id = fields.Char(required=True)
    display_name = fields.Char()
    avatar = fields.Binary(string="Avatar", attachment=True)
    avatar_url = fields.Char(string="Avatar URL")