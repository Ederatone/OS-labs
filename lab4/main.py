import struct
import math

BLK_SZ = 512
PTR_SZ = 4
PTRS_PER_BLK = BLK_SZ // PTR_SZ
DIRECT_CNT = 12


class FileNode:
    def __init__(self, is_dir=False):
        self.is_dir = is_dir
        self.ref_count = 0
        self.file_size = 0
        self.direct = [0] * DIRECT_CNT
        self.indirect = 0

    def __repr__(self):
        type_str = "DIR" if self.is_dir else "FILE"
        return f"[{type_str}] Size: {self.file_size} bytes | Refs: {self.ref_count}"


class FileDescriptor:
    def __init__(self, inode_idx, offset=0):
        self.inode_idx = inode_idx
        self.pos = offset


class VirtualFileSystem:
    def __init__(self, disk_size_bytes, max_files):
        self.total_blocks = disk_size_bytes // BLK_SZ
        self.max_files = max_files
        self.storage = bytearray(disk_size_bytes)
        self.bitmap = [False] * self.total_blocks

        # FIX: Reserve Block 0 to avoid confusion with NULL pointer (0)
        self.bitmap[0] = True

        self.nodes = [FileNode() for _ in range(max_files)]
        self.root_dir = {}
        self.descriptors = {}
        self._init_root()
        print("\n" + "=" * 60)
        print(f"SYSTEM INITIALIZED")
        print(f"Disk Size: {disk_size_bytes // 1024} KB | Total Blocks: {self.total_blocks}")
        print(f"Max Files: {max_files} | Block Size: {BLK_SZ} bytes")
        print("=" * 60 + "\n")

    def _init_root(self):
        self.nodes[0].is_dir = True
        self.nodes[0].ref_count = 1

    def _alloc_block(self):
        for i in range(self.total_blocks):
            if not self.bitmap[i]:
                self.bitmap[i] = True
                start = i * BLK_SZ
                self.storage[start: start + BLK_SZ] = b'\x00' * BLK_SZ
                return i
        raise Exception("Disk Full")

    def _release_block(self, blk_idx):
        if 0 < blk_idx < self.total_blocks:
            self.bitmap[blk_idx] = False

    def _get_phys_block(self, inode, log_blk_idx, alloc=False):
        if log_blk_idx < DIRECT_CNT:
            if inode.direct[log_blk_idx] == 0:
                if not alloc: return 0
                inode.direct[log_blk_idx] = self._alloc_block()
            return inode.direct[log_blk_idx]

        rel_idx = log_blk_idx - DIRECT_CNT
        if rel_idx >= PTRS_PER_BLK:
            raise Exception("File too big")

        if inode.indirect == 0:
            if not alloc: return 0
            inode.indirect = self._alloc_block()

        ptr_offset = inode.indirect * BLK_SZ + (rel_idx * 4)
        existing_ptr = struct.unpack('<I', self.storage[ptr_offset:ptr_offset + 4])[0]

        if existing_ptr == 0:
            if not alloc: return 0
            new_blk = self._alloc_block()
            self.storage[ptr_offset:ptr_offset + 4] = struct.pack('<I', new_blk)
            return new_blk

        return existing_ptr

    def create(self, name):
        if name in self.root_dir:
            print(f"[!] Error: '{name}' already exists.")
            return

        free_idx = -1
        for i in range(1, self.max_files):
            if self.nodes[i].ref_count == 0:
                free_idx = i
                break

        if free_idx == -1:
            print("[!] Error: Max files limit reached")
            return

        self.nodes[free_idx] = FileNode(is_dir=False)
        self.nodes[free_idx].ref_count = 1
        self.root_dir[name] = free_idx
        print(f"[+] Created file '{name}' (Inode {free_idx})")

    def ls(self):
        print("\n" + "-" * 60)
        print(f"{'FILENAME':<20} | {'INODE':<6} | {'TYPE':<5} | {'SIZE':<8} | {'REFS':<4}")
        print("-" * 60)
        if not self.root_dir:
            print("(empty directory)")
        for fname, idx in self.root_dir.items():
            node = self.nodes[idx]
            ftype = "DIR" if node.is_dir else "FILE"
            print(f"{fname:<20} | {idx:<6} | {ftype:<5} | {node.file_size:<8} | {node.ref_count:<4}")
        print("-" * 60 + "\n")

    def stat(self, name):
        if name not in self.root_dir:
            print(f"[!] Error: '{name}' not found")
            return
        idx = self.root_dir[name]
        node = self.nodes[idx]
        print(f"\n--- STAT: {name} ---")
        print(f"Inode Index: {idx}")
        print(f"Type:        {'DIRECTORY' if node.is_dir else 'REGULAR FILE'}")
        print(f"Size:        {node.file_size} bytes")
        print(f"Hard Links:  {node.ref_count}")
        used_direct = [x for x in node.direct if x != 0]
        print(f"Blocks (Dir): {len(used_direct)} allocated")
        print(f"Indirect Blk: {'Yes' if node.indirect != 0 else 'No'}")
        print("-" * 20)

    def link(self, src, dst):
        if src not in self.root_dir:
            print(f"[!] Error: Source '{src}' missing")
            return
        if dst in self.root_dir:
            print(f"[!] Error: Dest '{dst}' exists")
            return
        idx = self.root_dir[src]
        self.nodes[idx].ref_count += 1
        self.root_dir[dst] = idx
        print(f"[+] Hard link created: '{dst}' -> Inode {idx}")

    def unlink(self, name):
        if name not in self.root_dir:
            print(f"[!] Error: '{name}' not found")
            return
        idx = self.root_dir[name]
        del self.root_dir[name]
        node = self.nodes[idx]
        node.ref_count -= 1
        print(f"[-] Unlinked '{name}'. Remaining Refs: {node.ref_count}")
        self._check_delete(idx)

    def _check_delete(self, idx):
        node = self.nodes[idx]
        is_open = any(desc.inode_idx == idx for desc in self.descriptors.values())
        if node.ref_count <= 0 and not is_open:
            print(f"    >>> Garbage Collector: Freeing blocks for Inode {idx}...")
            count = 0
            for i in range(DIRECT_CNT):
                if node.direct[i] != 0:
                    self._release_block(node.direct[i])
                    node.direct[i] = 0
                    count += 1
            if node.indirect != 0:
                base = node.indirect * BLK_SZ
                for j in range(PTRS_PER_BLK):
                    chunk = self.storage[base + j * 4: base + (j + 1) * 4]
                    ptr = struct.unpack('<I', chunk)[0]
                    if ptr != 0:
                        self._release_block(ptr)
                        count += 1
                self._release_block(node.indirect)
                node.indirect = 0
            node.file_size = 0
            print(f"    >>> Freed {count} blocks.")

    def open(self, name):
        if name not in self.root_dir:
            print(f"[!] Error: '{name}' not found")
            return -1
        fd = 0
        while fd in self.descriptors:
            fd += 1
        idx = self.root_dir[name]
        self.descriptors[fd] = FileDescriptor(idx, 0)
        print(f"[*] Opened '{name}' with FD {fd}")
        return fd

    def close(self, fd):
        if fd in self.descriptors:
            idx = self.descriptors[fd].inode_idx
            del self.descriptors[fd]
            print(f"[*] Closed FD {fd}")
            self._check_delete(idx)
        else:
            print("[!] Error: Invalid FD")

    def seek(self, fd, offset):
        if fd not in self.descriptors: return
        self.descriptors[fd].pos = offset
        print(f"[*] Seek FD {fd} -> Offset {offset}")

    def write(self, fd, data):
        if fd not in self.descriptors: return
        if isinstance(data, str): data = data.encode('utf-8')
        desc = self.descriptors[fd]
        node = self.nodes[desc.inode_idx]
        written = 0
        total = len(data)
        while written < total:
            log_blk = desc.pos // BLK_SZ
            offset_in_blk = desc.pos % BLK_SZ
            phys = self._get_phys_block(node, log_blk, alloc=True)
            chunk = min(total - written, BLK_SZ - offset_in_blk)
            start = phys * BLK_SZ + offset_in_blk
            self.storage[start: start + chunk] = data[written: written + chunk]
            desc.pos += chunk
            written += chunk
            if desc.pos > node.file_size:
                node.file_size = desc.pos
        print(f"[>] Wrote {written} bytes to FD {fd}. New File Size: {node.file_size}")

    def read(self, fd, size):
        if fd not in self.descriptors: return b""
        desc = self.descriptors[fd]
        node = self.nodes[desc.inode_idx]
        if desc.pos >= node.file_size:
            return b""
        to_read = min(size, node.file_size - desc.pos)
        result = bytearray()
        read_count = 0
        while read_count < to_read:
            log_blk = desc.pos // BLK_SZ
            offset_in_blk = desc.pos % BLK_SZ
            phys = self._get_phys_block(node, log_blk, alloc=False)
            chunk_sz = min(to_read - read_count, BLK_SZ - offset_in_blk)
            if phys == 0:
                result.extend(b'\x00' * chunk_sz)
            else:
                start = phys * BLK_SZ + offset_in_blk
                result.extend(self.storage[start: start + chunk_sz])
            desc.pos += chunk_sz
            read_count += chunk_sz
        return bytes(result)

    def truncate(self, name, size):
        if name not in self.root_dir: return
        idx = self.root_dir[name]
        node = self.nodes[idx]
        old_size = node.file_size
        node.file_size = size
        if size < old_size:
            print(f"[*] Truncated '{name}': {old_size} -> {size} bytes (Shrink)")
        else:
            print(f"[*] Truncated '{name}': {old_size} -> {size} bytes (Expand/Sparse)")


def demo():
    fs = VirtualFileSystem(500 * 1024, 100)
    print("=== STEP 1: FILE CREATION ===")
    fs.create("notes.txt")
    fs.create("photo.jpg")
    fs.ls()
    print("=== STEP 2: HARD LINKING ===")
    fs.link("notes.txt", "notes_backup.txt")
    fs.stat("notes_backup.txt")
    print("=== STEP 3: WRITING DATA ===")
    fd = fs.open("notes.txt")
    fs.write(fd, "System Programming Lab 4 Test Data.")
    print("\n=== STEP 4: READING DATA ===")
    fs.seek(fd, 0)
    data = fs.read(fd, 50)
    print(f"READ OUTPUT: '{data.decode('utf-8')}'")
    print("\n=== STEP 5: TRUNCATE & SPARSE FILES ===")
    fs.truncate("notes.txt", 2000)
    fs.stat("notes.txt")
    print("Reading 'Hole' (Zeros) from offset 1500:")
    fs.seek(fd, 1500)
    zeros = fs.read(fd, 10)
    print(f"OUTPUT: {list(zeros)}")
    print("\n=== STEP 6: DELETION & GARBAGE COLLECTION ===")
    fs.unlink("notes.txt")
    fs.ls()
    print("Closing file descriptor (triggering cleanup)...")
    fs.close(fd)
    print("Unlinking backup...")
    fs.unlink("notes_backup.txt")
    print("\n=== DEMO COMPLETE ===")


if __name__ == "__main__":
    demo()