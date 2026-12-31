from torch.utils.data import DataLoader, random_split
import torch
import torchvision.transforms as transforms
from torchvision.models import vit_b_16
import sys
import time
import os

from hdf5_dataset import HDF5Dataset

def train_model(model, criterion, optimizer, train_loader, val_loader, epochs):
    # note that "cuda" is used as a general reference to GPUs,
    # even when running on AMD GPUs that use ROCm
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model.to(device)
    for epoch in range(epochs):
        epoch_start = time.time()
        print(f"Starting epoch {epoch+1}.")
        model.train()
        running_loss = 0.0
        for images, labels in train_loader:
            images, labels = images.to(device), labels.to(device)
            optimizer.zero_grad()
            outputs = model(images)
            loss = criterion(outputs, labels)
            loss.backward()
            optimizer.step()
            running_loss += loss.item()
        print(f"Epoch {epoch+1}, Training Loss: {running_loss/len(train_loader)}")
        # Validation step
        model.eval()
        correct = 0
        total = 0
        with torch.no_grad():
            for images, labels in val_loader:
                images, labels = images.to(device), labels.to(device)
                outputs = model(images)
                _, predicted = torch.max(outputs, 1)
                total += labels.size(0)
                correct += (predicted == labels).sum().item()
        print(f"Validation Accuracy: {100 * correct / total}%")
        print(f"Time: {round(time.time() - epoch_start, 2)}s")


if __name__ == "__main__":
    # Define transformations for dataset
    transform = transforms.Compose(
        [
            transforms.Resize(256),
            transforms.CenterCrop(224),
            transforms.ToTensor(),
            transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
        ]
    )

    model = vit_b_16(weights="DEFAULT")
    criterion = torch.nn.CrossEntropyLoss()
    optimizer = torch.optim.Adam(model.parameters(), lr=0.001)

    EPOCHS = 5
    with HDF5Dataset("train_images.hdf5", transform=transform) as full_train_dataset:
        # Subset the dataset for benchmarking
        full_train_dataset = torch.utils.data.Subset(
            full_train_dataset, range(0, int(0.1 * len(full_train_dataset)))
        )
        # Splitting the dataset into train and validation sets
        train_size = int(0.8 * len(full_train_dataset))
        val_size = len(full_train_dataset) - train_size
        train_dataset, val_dataset = random_split(
            full_train_dataset, [train_size, val_size]
        )
        # Start the workers with fork, as before Python 3.14, where the default
        # became forkserver. It would need the dataset pickled, but its open HDF5
        # file can't be.
        train_loader = DataLoader(
            train_dataset, batch_size=32, shuffle=True, num_workers=7,
            multiprocessing_context="fork",
        )
        val_loader = DataLoader(
            val_dataset, batch_size=32, shuffle=True, num_workers=7,
            multiprocessing_context="fork",
        )
        print(f"Training for {EPOCHS} epochs in total.")
        train_model(model, criterion, optimizer, train_loader, val_loader, epochs=EPOCHS)
