import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
import server


class BoardJobs(unittest.TestCase):
    def test_connected_inputs(self):
        with tempfile.TemporaryDirectory() as d, patch.multiple(server, SETTINGS=dict(output_dir=d, comfy_dir=d, client_id='test'), COMFY=Mock(), RUNS_FILE=d+'/runs.json'):
            Path(d, 'input').mkdir()
            for name in ['a.png','b.png']:
                Path(d,name).write_bytes(name.encode())
            server.COMFY.http.return_value = {'prompt_id':'job'}
            for count in [0,1,2]:
                body = dict(target='local',mode='video',prompt='camera pans',images=['a.png','b.png'][:count],model='test.safetensors')
                result = server.board_generate(body)
                self.assertTrue(result['ok'], result)
                graph = server.COMFY.http.call_args.kwargs['payload']['prompt']
                self.assertEqual(graph['6']['inputs']['prompt'],'camera pans')
                self.assertEqual(graph['2']['inputs']['unet_name'],'test.safetensors')
                images = [node['inputs']['image'] for node in graph.values() if node['class_type']=='LoadImage']
                self.assertEqual(len(images),count)
                self.assertEqual(sorted(Path(d,'input',i).read_text() for i in images),body['images'])

    def test_image_mode_and_fp8_rewrite(self):
        with tempfile.TemporaryDirectory() as d, patch.multiple(server, SETTINGS=dict(output_dir=d, comfy_dir=d, client_id='test'), COMFY=Mock(), RUNS_FILE=d+'/runs.json'):
            server.COMFY.http.return_value = {'prompt_id': 'img1'}
            res = server.board_generate(dict(target='local', mode='image', prompt='a red fox', model='flux_custom.safetensors'))
            self.assertTrue(res['ok'], res)
            graph = server.COMFY.http.call_args.kwargs['payload']['prompt']
            self.assertTrue(any(n.get('inputs', {}).get('ckpt_name') == 'flux_custom.safetensors' for n in graph.values()))

            fp8 = 'minimax_h3_fl2va_pruned_fp8_scaled.safetensors'
            res_fp8 = server.board_generate(dict(target='local', mode='video', prompt='snowfall', model=fp8))
            self.assertTrue(res_fp8['ok'], res_fp8)
            g2 = server.COMFY.http.call_args.kwargs['payload']['prompt']
            self.assertEqual(g2['1']['class_type'], 'CLIPLoader')
            self.assertEqual(g2['2']['inputs']['unet_name'], fp8)
            self.assertEqual(g2['9']['inputs']['steps'], 20)
            self.assertNotIn('3', g2)

    def test_cloud_upload_and_download_result(self):
        with tempfile.TemporaryDirectory() as d, patch.multiple(server, SETTINGS=dict(output_dir=d, comfy_dir=d, client_id='test', cloud_comfy_url='http://cloud.test:8188'), RUNS_FILE=d+'/runs.json'):
            Path(d, 'ref.png').write_bytes(b'PNGDATA')
            client = Mock(base='http://cloud.test:8188')
            client.probe.return_value = {'system': {}}
            client.http.return_value = {'prompt_id': 'cjob1'}
            client.object_info.return_value = {}
            upload_resp = io.BytesIO(json.dumps({'name': 'uploaded_ref.png'}).encode())
            download_resp = io.BytesIO(b'MP4BYTES')
            with patch.object(server, 'board_client', return_value=client), \
                 patch('urllib.request.urlopen') as mock_open:
                mock_open.return_value.__enter__.side_effect = [upload_resp, download_resp]
                gen = server.board_generate(dict(target='cloud', mode='video', prompt='cloud shot', images=['ref.png']))
                self.assertTrue(gen['ok'], gen)
                self.assertEqual(gen['endpoint'], 'http://cloud.test:8188')
                self.assertIn('/upload/image', mock_open.call_args_list[0].args[0].full_url)

                client.http.return_value = {'cjob1': {
                    'status': {'completed': True},
                    'outputs': {'10': {'videos': [{'filename': 'out.mp4', 'subfolder': '', 'type': 'output'}]}}
                }}
                done = server.board_result(dict(target='cloud', endpoint='http://cloud.test:8188', id='cjob1'))
                self.assertEqual(done['state'], 'done')
                self.assertEqual(len(done['outputs']), 1)
                saved = Path(d, done['outputs'][0]['path'])
                self.assertEqual(saved.read_bytes(), b'MP4BYTES')

    def test_history_is_scoped_to_server_and_job(self):
        client = Mock(base='http://localhost:8188')
        with patch.object(server,'board_client',return_value=client):
            client.http.return_value={'other':{'status':{'completed':True}}}
            body=dict(target='local',endpoint=client.base,id='expected')
            self.assertEqual(server.board_result(body)['state'],'queued')
            client.http.assert_called_once_with('/history/expected')
            client.http.return_value={'expected':{'status':{'status_str':'error'}}}
            self.assertEqual(server.board_result(body)['state'],'error')
            with self.assertRaises(ValueError):
                server.board_result(dict(body,endpoint='http://localhost:9999'))
            with self.assertRaises(ValueError):
                server.board_result(dict(body, id=None))

    def test_gpu_models_unconfigured_target_returns_400(self):
        with patch.object(server, 'SETTINGS', {'remote_gpu': False, 'cloud_comfy_url': ''}):
            sent = []
            handler = server.Handler.__new__(server.Handler)
            handler.send_json = lambda obj, code=200: sent.append((code, obj))
            handler.api('GET', '/api/gpu/models', {'target': 'cloud'}, {})
            self.assertEqual(len(sent), 1)
            self.assertEqual(sent[0][0], 400)
            self.assertFalse(sent[0][1]['ok'])
