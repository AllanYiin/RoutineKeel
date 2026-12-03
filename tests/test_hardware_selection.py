import json
from types import SimpleNamespace

import pytest
from flow_base.runtime import FlowError, Runtime
from flow_base.workspace import Manifest, Task

from flow_base import hardware
from flow_base import runtime as runtime_module


def test_detector_handles_csv_names_and_unknown_memory():
    rows=hardware.parse_devices('"NVIDIA, Test GPU", 560.00, 8192, 4096\nOther, 560.00, N/A, N/A\n')
    assert rows[0]['name']=='NVIDIA, Test GPU'
    assert rows[0]['memory_total_bytes']==8192*1024**2 and rows[1]['memory_free_bytes'] is None


def test_driver_available_without_smi_is_detected(monkeypatch):
    monkeypatch.setattr(hardware,'nvidia_smi_path',lambda:None)
    calls=[]
    def run(args,timeout):
        calls.append((args,timeout));return json.dumps({'status':'available','device_count':1,'reason':'cuda_driver_api'})
    gpu=hardware.inspect_gpu(run)
    assert gpu['status']=='detected' and not gpu['backend_verified']
    assert calls[0][0][-1]=='--cuda-driver' and calls[0][1]==10


def test_failed_probe_stays_unknown(monkeypatch):
    monkeypatch.setattr(hardware,'nvidia_smi_path',lambda:None)
    def run(*a,**kw):raise FlowError('PROCESS_TIMEOUT','timeout')
    gpu=hardware.inspect_gpu(run)
    assert gpu['cuda']['status']=='unknown' and gpu['cuda']['reason']=='PROCESS_TIMEOUT'


@pytest.mark.parametrize('visible',['','-1'])
def test_environment_can_disable_cuda_before_loading_driver(monkeypatch,visible):
    monkeypatch.setattr(hardware.platform,'system',lambda:'Linux')
    monkeypatch.setenv('CUDA_VISIBLE_DEVICES',visible)
    monkeypatch.setattr(hardware.ctypes,'CDLL',lambda *_:pytest.fail('disabled driver must not be loaded'))
    assert hardware.cuda_driver_probe()['status']=='disabled'


def test_smi_failure_does_not_hide_working_cuda_driver(monkeypatch):
    monkeypatch.setattr(hardware,'nvidia_smi_path',lambda:'smi')
    def run(args,timeout):
        if args[0]=='smi':raise FlowError('PROCESS_FAILED','smi broken')
        return json.dumps({'status':'available','device_count':1})
    result=hardware.inspect_gpu(run)
    assert result['status']=='detected' and result['diagnostics'][0]['error']=='PROCESS_FAILED'


def test_host_passes_snapshot_through_optional_generic_hook(tmp_path,monkeypatch):
    manifest=Manifest(id='example',version='1.0.0',title='Example',description='Generic',
                      package='example.whl',sha256='0'*64,keywords=['example'])
    task=Task(tmp_path,manifest)
    snapshot={'schema_version':1,'gpu':{'status':'unknown'}}
    observed=[]
    task._adapter=SimpleNamespace(configuration=lambda values:values,
        resolve_environment=lambda config,env:observed.append(env) or {'resolved':config})
    monkeypatch.setattr(runtime_module,'inspect_environment',lambda *_:snapshot)
    assert task.configuration(Runtime(tmp_path/'state'),{'x':1})=={'resolved':{'x':1}}
    assert observed==[snapshot]
