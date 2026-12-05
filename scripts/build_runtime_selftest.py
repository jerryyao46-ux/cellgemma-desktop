"""Offline packaged-runtime import, tiny Gemma4, CUDA, and H5AD smoke test.
This test uses only a random tiny technical fixture, never biological predictions.
"""
from __future__ import annotations
import argparse
import importlib
import importlib.metadata
import inspect
import json
import os
from pathlib import Path
import sys
import traceback


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    root = Path(sys.executable).resolve().parent.parent
    assert (root / 'runtime' / f'python{sys.version_info.major}{sys.version_info.minor}._pth').is_file(), 'Must run using bundled runtime/python.exe'
    os.environ['HF_HUB_OFFLINE'] = '1'
    os.environ['TRANSFORMERS_OFFLINE'] = '1'
    os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
    report = {'executable': sys.executable, 'prefix': sys.prefix, 'sys_path': sys.path, 'isolated': sys.flags.isolated, 'packages': {}, 'checks': {}}
    try:
        assert sys.flags.isolated == 1
        assert all(Path(p).resolve().is_relative_to(root) for p in sys.path)
        for package, module in [('torch','torch'), ('transformers','transformers'), ('PySide6','PySide6'), ('shiboken6','shiboken6'), ('huggingface-hub','huggingface_hub'), ('hf-xet','hf_xet'), ('accelerate','accelerate'), ('safetensors','safetensors'), ('tokenizers','tokenizers'), ('anndata','anndata'), ('h5py','h5py'), ('numpy','numpy'), ('scipy','scipy'), ('pandas','pandas'), ('kernels','kernels')]:
            obj = importlib.import_module(module)
            path = Path(obj.__file__).resolve()
            assert path.is_relative_to(root), (package, str(path))
            report['packages'][package] = {'version': importlib.metadata.version(package), 'file': str(path)}
        import torch
        if os.name == 'nt':
            import ctypes
            kernel = ctypes.WinDLL('kernel32', use_last_error=True)
            kernel.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
            kernel.GetModuleHandleW.restype = ctypes.c_void_p
            kernel.GetModuleFileNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_ulong]
            kernel.GetModuleFileNameW.restype = ctypes.c_ulong
            native = {}
            for dll in ('msvcp140.dll', 'vcruntime140.dll', 'vcruntime140_1.dll'):
                handle = kernel.GetModuleHandleW(dll)
                assert handle, f'Required native runtime is not loaded: {dll}'
                buffer = ctypes.create_unicode_buffer(32768)
                assert kernel.GetModuleFileNameW(handle, buffer, len(buffer))
                native[dll] = buffer.value
                assert Path(buffer.value).resolve().is_relative_to(root), (dll, buffer.value)
            report['checks']['app_local_msvc_loaded'] = native
        import numpy as np
        import anndata
        import pandas as pd
        from scipy import sparse
        from transformers import AutoModelForCausalLM, Gemma4TextConfig, AutoTokenizer
        from transformers.models.gemma4.modeling_gemma4 import Gemma4ForCausalLM
        from safetensors.torch import save_file, load_file
        from PySide6 import QtCore, QtWebEngineCore, QtWebEngineWidgets
        from cellgemma.data_io import import_expression
        report['checks']['gemma4_inspect_source_chars'] = len(inspect.getsource(Gemma4ForCausalLM))
        config = Gemma4TextConfig(vocab_size=128, hidden_size=32, intermediate_size=64, num_hidden_layers=2, num_attention_heads=4, num_key_value_heads=2, head_dim=8, global_head_dim=8, hidden_size_per_layer_input=8, vocab_size_per_layer_input=128, max_position_embeddings=64, sliding_window=32, layer_types=['sliding_attention','full_attention'])
        model = AutoModelForCausalLM.from_config(config, attn_implementation='sdpa').eval()
        with torch.inference_mode():
            output = model.generate(torch.tensor([[2, 5, 6]]), max_new_tokens=2, do_sample=False, pad_token_id=0)
        report['checks']['tiny_gemma4_cpu_generation_shape'] = list(output.shape)
        assert output.shape == (1, 5)
        report['checks']['cuda_available'] = torch.cuda.is_available()
        if torch.cuda.is_available():
            tensor = torch.arange(8, dtype=torch.float32, device='cuda')
            assert float((tensor * tensor).sum().item()) == 140.0
            report['checks']['cuda_device'] = torch.cuda.get_device_name(0)
            report['checks']['cuda_tensor_sum_squares'] = 140.0
        tensor_file = args.output / 'fixture.safetensors'
        save_file({'test': torch.arange(4)}, str(tensor_file))
        assert load_file(str(tensor_file))['test'].tolist() == [0,1,2,3]
        fixture = args.output / 'fixture.h5ad'
        ad = anndata.AnnData(X=sparse.csr_matrix(np.asarray([[1.,2.,3.],[3.,4.,5.]], dtype=np.float32)), var=pd.DataFrame(index=['TP53','EGFR','GAPDH']))
        ad.write_h5ad(fixture)
        imported = import_expression(str(fixture), scale='log1p')
        assert imported['genes'] == ['TP53','EGFR','GAPDH']
        assert imported['values'] == [2.,3.,4.]
        report['checks']['h5ad_import'] = {'genes': imported['genes'], 'values': imported['values'], 'cells_count': imported['cells_count']}
        qt_root = Path(QtCore.__file__).resolve().parent
        resources = list(qt_root.rglob('qtwebengine_resources.pak'))
        processes = list(qt_root.rglob('QtWebEngineProcess.exe'))
        locales = list(qt_root.rglob('zh-CN.pak'))
        assert resources and processes and locales
        report['checks']['qt_webengine'] = {'resources': [str(p) for p in resources], 'process': [str(p) for p in processes], 'chinese_locale': [str(p) for p in locales]}
        # Torch operator proxies and Shiboken's embedded support ZIP expose virtual
        # relative __file__ names; they are not disk paths or global imports.
        virtual = {name: str(module.__file__) for name, module in tuple(sys.modules.items()) if getattr(module, '__file__', None) and not Path(module.__file__).is_absolute()}
        outside = {name: str(module.__file__) for name, module in tuple(sys.modules.items()) if getattr(module, '__file__', None) and Path(module.__file__).is_absolute() and not Path(module.__file__).resolve().is_relative_to(root)}
        assert not outside, outside
        report['checks']['virtual_embedded_modules'] = virtual
        report['checks']['all_loaded_disk_files_inside_distribution'] = True
        report['ok'] = True
    except Exception:
        report['ok'] = False
        report['error'] = traceback.format_exc()
        raise
    finally:
        (args.output / 'runtime-selftest.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
