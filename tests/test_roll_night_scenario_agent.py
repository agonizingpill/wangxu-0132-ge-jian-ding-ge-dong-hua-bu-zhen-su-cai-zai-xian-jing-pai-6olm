"""夜戏一卷白卡校光、验光单、恢复与更正快照的端到端约定。"""
from runtime.storage import connect
from tests.setup_case import Scenario


class RollTicketsTests(Scenario):
    def register_pattern_frames(self):
        self.call('register-backup-frame', {
            'code': 'F-NIGHT-EDGE', 'take': 'A17', 'frame': 11,
            'palette': 'paper-warm', 'luma': 0.30000008, 'occluded': 0.05,
            'asset': 'NIGHT-EDGE-0011.dpx',
        }, 'operator')
        self.call('register-backup-frame', {
            'code': 'F-NIGHT-CLOAK', 'take': 'A17', 'frame': 121,
            'palette': 'paper-warm', 'luma': 0.30000016, 'occluded': 0.05,
            'asset': 'NIGHT-CLOAK-0121.dpx',
        }, 'operator')

    def roll_body(self, order='ORDER-NIGHT-01', **changes):
        body = {
            'code': order,
            'card': 'WARM-Q',
            'roll_code': 'NIGHT-REEL-01',
            'total_frames': 240,
            'black_frames': 80,
            'reshoot_slots': 1,
            'bands': [
                {
                    'code': 'EDGE-FAINT',
                    'label': '披风边沿最浅一丝光',
                    'luma': 0.30000008,
                    'count': 16,
                    'frame_code': 'F-NIGHT-EDGE',
                },
                {
                    'code': 'CLOAK-MAIN',
                    'label': '披风主体暗纹',
                    'luma': 0.30000016,
                    'count': 144,
                    'frame_code': 'F-NIGHT-CLOAK',
                },
            ],
        }
        body.update(changes)
        return body

    def band_by_code(self, ticket):
        return {band['code']: band for band in ticket['bands']}

    def test_first_ticket_counts_black_and_keeps_two_levels_distinct(self):
        self.register_pattern_frames()
        ticket = self.call('inspect-roll', self.roll_body(), 'operator')

        self.assertEqual(ticket['status'], 'issued')
        self.assertEqual(ticket['card_revision'], 1)
        self.assertEqual(ticket['total_frames'], 240)
        self.assertEqual(ticket['black_frames'], 80)
        self.assertEqual(ticket['textured_frames'], 160)
        # The old six-decimal interface collapsed every sub-micro signal to 0.
        self.assertEqual(ticket['legacy_round6_black_frames'], 240)

        bands = self.band_by_code(ticket)
        self.assertEqual(bands['EDGE-FAINT']['corrected'], 2e-7)
        self.assertEqual(bands['CLOAK-MAIN']['corrected'], 4e-7)
        self.assertLess(bands['EDGE-FAINT']['corrected'], bands['CLOAK-MAIN']['corrected'])
        self.assertTrue(ticket['levels_distinguishable'])
        self.assertEqual(ticket['visible_depth_order'], ['EDGE-FAINT', 'CLOAK-MAIN'])

        # One slot goes to the 144-frame main band: broader coverage and the
        # larger margin above the black point.
        self.assertEqual(ticket['reshoot_slots'], 1)
        self.assertEqual(ticket['reshoot_band'], 'CLOAK-MAIN')
        self.assertEqual(ticket['reshoot_frame'], 'F-NIGHT-CLOAK')
        self.assertEqual(ticket['reshoot_frame_code'], 'F-NIGHT-CLOAK')
        self.assertEqual(ticket['reshoot_asset'], 'NIGHT-CLOAK-0121.dpx')
        self.assertEqual(ticket['reshoot']['corrected_text'], '0.000000400000')

        edge = self.call('correct-luma', {'code': 'WARM-Q', 'luma': 0.30000008})
        main = self.call('correct-luma', {'code': 'WARM-Q', 'luma': 0.30000016})
        self.assertEqual(edge['corrected'], 2e-7)
        self.assertEqual(main['corrected'], 4e-7)
        self.assertFalse(edge['black'])
        self.assertFalse(main['black'])

    def test_original_order_recovers_opening_snapshot_and_reshoot_frame(self):
        self.register_pattern_frames()
        body = self.roll_body()
        ticket = self.call('inspect-roll', body, 'operator')
        self.assertEqual(ticket['order_code'], 'ORDER-NIGHT-01')

        recovered = self.call('get-inspection-order', {'order_no': 'ORDER-NIGHT-01'}, 'viewer')
        self.assertEqual(recovered['card_revision'], 1)
        self.assertEqual(recovered['black_frames'], 80)
        self.assertEqual([band['luma'] for band in recovered['bands']], [0.30000008, 0.30000016])
        self.assertEqual(recovered['reshoot_frame'], 'F-NIGHT-CLOAK')
        self.assertEqual(recovered['reshoot_asset'], 'NIGHT-CLOAK-0121.dpx')

        repeat = self.call('inspect-roll', body, 'operator')
        self.assertEqual(repeat['order_code'], 'ORDER-NIGHT-01')
        with connect(self.path) as conn:
            count = conn.execute('SELECT count(*) FROM roll_inspection_orders').fetchone()[0]
            stored = conn.execute(
                'SELECT card_revision, black_frames, reshoot_frame FROM roll_inspection_orders WHERE code=?',
                ('ORDER-NIGHT-01',),
            ).fetchone()
        self.assertEqual(count, 1)
        self.assertEqual(tuple(stored), (1, 80, 'F-NIGHT-CLOAK'))

    def test_interrupted_acceptance_can_be_recovered_with_original_order(self):
        self.register_pattern_frames()
        body = self.roll_body('ORDER-INTERRUPT')
        accepted = self.call('open-roll-inspection', body, 'operator')
        self.assertEqual(accepted['status'], 'accepted')
        self.assertEqual(accepted['card_snapshot']['lower'], 0.3)

        fetched = self.call('get-roll-inspection', {'code': 'ORDER-INTERRUPT'}, 'operator')
        self.assertEqual(fetched['status'], 'accepted')

        ticket = self.call('recover-roll-inspection', {'code': 'ORDER-INTERRUPT'}, 'operator')
        self.assertEqual(ticket['status'], 'issued')
        self.assertEqual(ticket['black_frames'], 80)
        self.assertEqual(ticket['reshoot_frame'], 'F-NIGHT-CLOAK')

        recovered = self.call('get-inspection-ticket', {'code': 'ORDER-INTERRUPT'}, 'viewer')
        self.assertEqual(recovered['black_frames'], 80)
        self.assertEqual(recovered['reshoot_band'], 'CLOAK-MAIN')

    def test_late_black_correction_moves_next_roll_but_keeps_original_ticket(self):
        self.register_pattern_frames()
        first = self.call('inspect-roll', self.roll_body('ORDER-NIGHT-01'), 'operator')
        self.assertEqual(first['black_frames'], 80)

        self.call('revise-white-card', {
            'code': 'WARM-Q',
            'if_revision': 1,
            'take': 'A17',
            'sensor': 'CAM-A',
            'lower': 0.30000010,
            'median': 0.5,
            'upper': 0.8,
            'take_seen': 1,
            'witness': '晚到的黑位更正记录',
        }, 'operator')

        second = self.call('inspect-roll', self.roll_body('ORDER-NIGHT-02'), 'operator')
        self.assertEqual(second['card_revision'], 2)
        self.assertEqual(second['black_frames'], 96)
        self.assertEqual(second['textured_frames'], 144)

        bands = self.band_by_code(second)
        self.assertTrue(bands['EDGE-FAINT']['is_black'])
        self.assertEqual(bands['EDGE-FAINT']['corrected'], 0.0)
        self.assertEqual(bands['EDGE-FAINT']['visible_frames'], 0)
        self.assertFalse(bands['CLOAK-MAIN']['is_black'])
        self.assertGreater(bands['CLOAK-MAIN']['corrected'], 0.0)
        self.assertEqual(bands['CLOAK-MAIN']['visible_frames'], 144)
        self.assertEqual(second['reshoot_band'], 'CLOAK-MAIN')
        self.assertEqual(second['reshoot_frame'], 'F-NIGHT-CLOAK')
        self.assertGreater(second['reshoot']['corrected'], 0.0)

        edge_api = self.call('correct-luma', {'code': 'WARM-Q', 'luma': 0.30000008})
        main_api = self.call('correct-luma', {'code': 'WARM-Q', 'luma': 0.30000016})
        self.assertEqual((edge_api['corrected'], edge_api['black']), (0.0, True))
        self.assertGreater(main_api['corrected'], 0.0)
        self.assertFalse(main_api['black'])

        original = self.call('get-inspection-order', {'code': 'ORDER-NIGHT-01'}, 'viewer')
        self.assertEqual(original['card_revision'], 1)
        self.assertEqual(original['card_snapshot']['lower'], 0.3)
        self.assertEqual(original['black_frames'], 80)
        old_bands = self.band_by_code(original)
        self.assertEqual(old_bands['EDGE-FAINT']['corrected'], 2e-7)
        self.assertEqual(old_bands['CLOAK-MAIN']['corrected'], 4e-7)
        self.assertEqual(original['reshoot_frame'], 'F-NIGHT-CLOAK')

    def test_five_consecutive_rolls_all_issue(self):
        self.register_pattern_frames()
        for index in range(1, 6):
            body = self.roll_body(f'ORDER-FAST-{index:02d}', roll_code=f'NIGHT-REEL-{index:02d}')
            ticket = self.call('inspect-roll', body, 'operator')
            self.assertEqual(ticket['black_frames'], 80)
            self.assertEqual(ticket['textured_frames'], 160)
            self.assertEqual(ticket['reshoot_frame'], 'F-NIGHT-CLOAK')
        browse = self.call('browse-roll-inspection', {'limit': 100}, 'admin')
        self.assertEqual(sum(1 for item in browse['items'] if item['code'].startswith('ORDER-FAST-')), 5)

    def test_viewer_cannot_create_order_but_can_read_it(self):
        self.register_pattern_frames()
        body = self.roll_body('ORDER-VIEWER')
        self.rejected('inspect-roll', body, 'forbidden', 'viewer')
        self.call('inspect-roll', body, 'operator')
        record = self.call('get-inspection-order', {'code': 'ORDER-VIEWER'}, 'viewer')
        self.assertEqual(record['reshoot_band'], 'CLOAK-MAIN')

    def test_manifest_count_mismatch_is_rejected(self):
        self.register_pattern_frames()
        body = self.roll_body('ORDER-BAD-COUNT', black_frames=79)
        self.rejected('inspect-roll', body, 'manifest_count_mismatch', 'operator')
        self.assertEqual(self.call('browse-roll-inspection')['items'], [])

    def test_dirty_order_code_is_rejected(self):
        self.register_pattern_frames()
        body = self.roll_body(' bad / order ')
        self.rejected('inspect-roll', body, 'invalid_field', 'operator')

    def test_unknown_browse_filter_is_not_ignored(self):
        self.rejected('browse-roll-inspection', {'star_meter': 1}, 'unknown_fields')

    def test_same_order_code_with_different_manifest_is_conflict(self):
        self.register_pattern_frames()
        body = self.roll_body('ORDER-DUP')
        self.call('inspect-roll', body, 'operator')
        changed = self.roll_body('ORDER-DUP', roll_code='ANOTHER-REEL')
        self.rejected('inspect-roll', changed, 'duplicate_order', 'operator')

    def test_browse_filters_by_card(self):
        self.register_pattern_frames()
        self.call('inspect-roll', self.roll_body('ORDER-LIST-1'), 'operator')
        self.call('inspect-roll', self.roll_body('ORDER-LIST-2'), 'operator')
        results = self.call('browse-roll-inspection', {'card': 'WARM-Q', 'limit': 10}, 'viewer')
        codes = {item['code'] for item in results['items']}
        self.assertIn('ORDER-LIST-1', codes)
        self.assertIn('ORDER-LIST-2', codes)
