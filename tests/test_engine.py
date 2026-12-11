import unittest
from unittest.mock import patch
from buddy_engine import request_spec, is_external_tool

class EngineTests(unittest.TestCase):
    def test_offline(self):
        with self.assertRaises(ValueError): request_spec({},'test',[])
    def test_local(self):
        with patch.dict('os.environ',{'OPENAI_API_KEY':'not-a-real-key'}):
            url,body,headers=request_spec({'provider':'ollama','ollama_model':'test-model'},'test',[('You','hello')])
        self.assertEqual(url,'http://127.0.0.1:11434/api/chat')
        self.assertEqual(headers,{})
        self.assertFalse(body['stream'])
    def test_cloud_endpoint(self):
        with patch.dict('os.environ',{'OPENAI_API_KEY':'test-key'}):
            url,body,headers=request_spec({'provider':'openai','base_url':'https://example.invalid'},'test',[])
        self.assertEqual(url,'https://api.openai.com/v1/chat/completions')
        self.assertEqual(headers['Authorization'],'Bearer test-key')
    def test_actions(self):
        self.assertFalse(is_external_tool('todo.add'))
        self.assertTrue(is_external_tool('browser.open'))
        self.assertTrue(is_external_tool('plugin.run'))
if __name__=='__main__':unittest.main()
