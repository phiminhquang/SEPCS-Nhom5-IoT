"""Kịch bản huấn luyện mô hình phân loại xe điện đỗ trong ô."""

import os
import sys
_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
os.chdir(_ROOT)

import cv2
import glob
import random
import numpy as np
import onnx
from onnx import helper, TensorProto, numpy_helper


def relu(x):
    return np.maximum(0, x)


def softmax(x):
    e = np.exp(x - np.max(x, axis=-1, keepdims=True))
    return e / np.sum(e, axis=-1, keepdims=True)


def train_and_export_onnx(output_onnx="models/ev_car_classifier.onnx", epochs=1000, lr=0.001):
    car_files = glob.glob('dataset/cls/car/*.jpg')
    empty_files = glob.glob('dataset/cls/empty/*.jpg')

    if not car_files or not empty_files:
        print("Dataset not found! Please run generate_synthetic_cars.py first.")
        return

    random.seed(42)
    random.shuffle(car_files)
    random.shuffle(empty_files)

    n_tr_c = int(len(car_files) * 0.8)
    n_tr_e = int(len(empty_files) * 0.8)

    train_files = [(f, 1) for f in car_files[:n_tr_c]] + [(f, 0) for f in empty_files[:n_tr_e]]
    test_files = [(f, 1) for f in car_files[n_tr_c:]] + [(f, 0) for f in empty_files[n_tr_e:]]
    random.shuffle(train_files)
    random.shuffle(test_files)

    def load_dataset(file_list):
        X = []
        y = []
        for f, label in file_list:
            img = cv2.imread(f)
            img_resized = cv2.resize(img, (32, 32))
            ch = img_resized.transpose(2, 0, 1).astype(np.float32) / 255.0
            X.append(ch.flatten())
            y.append(label)
        return np.array(X, dtype=np.float32), np.array(y, dtype=np.int64)

    print(f"Loading dataset: {len(train_files)} train, {len(test_files)} test...")
    X_train, y_train = load_dataset(train_files)
    X_test, y_test = load_dataset(test_files)

    in_dim = 3 * 32 * 32
    hidden_dim = 64
    out_dim = 2

    np.random.seed(42)
    W1 = (np.random.randn(in_dim, hidden_dim) * np.sqrt(2.0 / in_dim)).astype(np.float32)
    b1 = np.zeros(hidden_dim, dtype=np.float32)

    W2 = (np.random.randn(hidden_dim, out_dim) * np.sqrt(2.0 / hidden_dim)).astype(np.float32)
    b2 = np.zeros(out_dim, dtype=np.float32)

    batch_size = 64
    N = len(X_train)

    mW1, vW1 = np.zeros_like(W1), np.zeros_like(W1)
    mb1, vb1 = np.zeros_like(b1), np.zeros_like(b1)
    mW2, vW2 = np.zeros_like(W2), np.zeros_like(W2)
    mb2, vb2 = np.zeros_like(b2), np.zeros_like(b2)
    beta1, beta2, eps = 0.9, 0.999, 1e-8
    t = 0

    history_loss = []
    history_test_acc = []

    print(f"Training Neural Network Classifier ({epochs} epochs)...")
    for epoch in range(epochs):
        indices = np.random.permutation(N)
        X_shuff = X_train[indices]
        y_shuff = y_train[indices]
        epoch_loss = 0.0
        n_batches = 0

        for start in range(0, N, batch_size):
            t += 1
            xb = X_shuff[start:start+batch_size]
            yb = y_shuff[start:start+batch_size]
            B = len(xb)

            z1 = xb @ W1 + b1
            a1 = relu(z1)
            z2 = a1 @ W2 + b2
            probs = softmax(z2)

            b_loss = -np.mean(np.log(probs[range(B), yb] + 1e-12))
            epoch_loss += b_loss
            n_batches += 1

            dscores = probs.copy()
            dscores[range(B), yb] -= 1.0
            dscores /= B

            dW2 = a1.T @ dscores
            db2 = np.sum(dscores, axis=0)

            da1 = dscores @ W2.T
            dz1 = da1 * (z1 > 0)

            dW1 = xb.T @ dz1
            db1 = np.sum(dz1, axis=0)

            mW1 = beta1 * mW1 + (1 - beta1) * dW1
            vW1 = beta2 * vW1 + (1 - beta2) * (dW1 ** 2)
            m_hat = mW1 / (1 - beta1 ** t)
            v_hat = vW1 / (1 - beta2 ** t)
            W1 -= lr * m_hat / (np.sqrt(v_hat) + eps)

            mb1 = beta1 * mb1 + (1 - beta1) * db1
            vb1 = beta2 * vb1 + (1 - beta2) * (db1 ** 2)
            m_hat = mb1 / (1 - beta1 ** t)
            v_hat = vb1 / (1 - beta2 ** t)
            b1 -= lr * m_hat / (np.sqrt(v_hat) + eps)

            mW2 = beta1 * mW2 + (1 - beta1) * dW2
            vW2 = beta2 * vW2 + (1 - beta2) * (dW2 ** 2)
            m_hat = mW2 / (1 - beta1 ** t)
            v_hat = vW2 / (1 - beta2 ** t)
            W2 -= lr * m_hat / (np.sqrt(v_hat) + eps)

            mb2 = beta1 * mb2 + (1 - beta1) * db2
            vb2 = beta2 * vb2 + (1 - beta2) * (db2 ** 2)
            m_hat = mb2 / (1 - beta1 ** t)
            v_hat = vb2 / (1 - beta2 ** t)
            b2 -= lr * m_hat / (np.sqrt(v_hat) + eps)

        print_interval = max(1, epochs // 10)
        if (epoch + 1) % print_interval == 0 or epoch == epochs - 1:
            z1_t = X_test @ W1 + b1
            a1_t = relu(z1_t)
            z2_t = a1_t @ W2 + b2
            preds_t = np.argmax(z2_t, axis=-1)
            test_acc = np.mean(preds_t == y_test) * 100.0
            avg_loss = epoch_loss / max(1, n_batches)
            history_loss.append(avg_loss)
            history_test_acc.append(test_acc)
            print(f"  Epoch {epoch+1:4d}/{epochs} - Train Loss: {avg_loss:.5f} - Test Accuracy: {test_acc:.2f}%", flush=True)

    # EXPORT SANG ONNX
    print(f"Exporting model to ONNX: {output_onnx}...", flush=True)
    os.makedirs(os.path.dirname(output_onnx), exist_ok=True)

    input_tensor = helper.make_tensor_value_info('input', TensorProto.FLOAT, [1, 3, 32, 32])
    output_tensor = helper.make_tensor_value_info('output', TensorProto.FLOAT, [1, 2])

    flatten_node = helper.make_node('Flatten', ['input'], ['flat'], axis=1)

    W1_init = numpy_helper.from_array(W1, name='W1')
    b1_init = numpy_helper.from_array(b1, name='b1')
    W2_init = numpy_helper.from_array(W2, name='W2')
    b2_init = numpy_helper.from_array(b2, name='b2')

    gemm1_node = helper.make_node('Gemm', ['flat', 'W1', 'b1'], ['z1'], alpha=1.0, beta=1.0)
    relu_node = helper.make_node('Relu', ['z1'], ['a1'])

    gemm2_node = helper.make_node('Gemm', ['a1', 'W2', 'b2'], ['z2'], alpha=1.0, beta=1.0)
    softmax_node = helper.make_node('Softmax', ['z2'], ['output'], axis=-1)

    graph_def = helper.make_graph(
        [flatten_node, gemm1_node, relu_node, gemm2_node, softmax_node],
        'ev_car_classifier',
        [input_tensor],
        [output_tensor],
        [W1_init, b1_init, W2_init, b2_init]
    )

    model_def = helper.make_model(graph_def, producer_name='iot_ai_vision', ir_version=10)
    model_def.opset_import[0].version = 13
    onnx.checker.check_model(model_def)
    onnx.save(model_def, output_onnx)

    file_size_kb = os.path.getsize(output_onnx) / 1024.0
    print(f"ONNX Model saved successfully! Size: {file_size_kb:.1f} KB", flush=True)

    # KIỂM THỬ TRÊN ONNXRUNTIME
    import onnxruntime as ort
    session = ort.InferenceSession(output_onnx)
    dummy_input = np.random.randn(1, 3, 32, 32).astype(np.float32)
    ort_out = session.run(None, {'input': dummy_input})[0]
    print(f"ONNXRuntime Test Inference Output Shape: {ort_out.shape}, Probabilities: {ort_out[0]}", flush=True)
    print("Verification complete! Ready for CPU deployment on any office PC.")

if __name__ == '__main__':
    train_and_export_onnx(epochs=1000)
