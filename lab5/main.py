import struct
import math

BLK_SZ = 512
PTR_SZ = 4
PTRS_PER_BLK = BLK_SZ // PTR_SZ
DIRECT_CNT = 12

FT_DIR = 0
FT_REG = 1
FT_LINK = 2

MAX_SYMLINK_DEPTH = 8


class FileNode:
    def __init__(self, ftype=FT_REG):
        self.ftype = ftype
        self.ref_count = 0
        self.file_size = 0
        self.direct = [0] * DIRECT_CNT
        self.indirect = 0
        self.dir_entries = {}
        self.sym_target = ""

    def __repr__(self):
        t_str = {FT_DIR: "DIR", FT_REG: "FILE", FT_LINK: "LINK"}[self.ftype]
        return f"[{t_str}] Size: {self.file_size} | Refs: {self.ref_count}"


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
        self.bitmap[0] = True

        self.nodes = [FileNode(FT_REG) for _ in range(max_files)]
        self.descriptors = {}
        self.cwd = 0

        self._init_root()
        print("\n" + "=" * 60)
        print(f"SYSTEM INITIALIZED")
        print(f"Disk: {disk_size_bytes // 1024} KB | Inodes: {max_files} | Block: {BLK_SZ}")
        print("=" * 60 + "\n")

    def _init_root(self):
        root = self.nodes[0]
        root.ftype = FT_DIR
        root.ref_count = 1
        root.dir_entries = {".": 0, "..": 0}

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

    def _alloc_inode(self, ftype):
        for i in range(1, self.max_files):
            if self.nodes[i].ref_count == 0:
                self.nodes[i] = FileNode(ftype)
                self.nodes[i].ref_count = 1
                return i
        return -1

    def _resolve_path(self, path, follow_last_symlink=True):
        if not path: return self.cwd, None

        parts = [p for p in path.split('/') if p]
        curr_inode_idx = 0 if path.startswith('/') else self.cwd

        for i, part in enumerate(parts):
            curr_node = self.nodes[curr_inode_idx]

            if curr_node.ftype != FT_DIR:
                return -1, None

            if part not in curr_node.dir_entries:
                if i == len(parts) - 1:
                    return curr_inode_idx, part
                else:
                    return -1, None

            next_idx = curr_node.dir_entries[part]
            next_node = self.nodes[next_idx]

            if next_node.ftype == FT_LINK:
                if i == len(parts) - 1 and not follow_last_symlink:
                    return curr_inode_idx, part

                target_path = next_node.sym_target

                depth = 0
                if hasattr(self, '_sym_depth'): depth = self._sym_depth
                if depth > MAX_SYMLINK_DEPTH:
                    print(f"[!] Error: Symlink loop detected at '{part}'")
                    return -1, None

                self._sym_depth = depth + 1

                remaining_path = "/".join(parts[i + 1:])
                if remaining_path:
                    new_path = target_path + "/" + remaining_path
                else:
                    new_path = target_path

                if target_path.startswith('/'):
                    result = self._resolve_path(new_path, follow_last_symlink)
                else:
                    base_dir_path = self._reconstruct_path(curr_inode_idx)
                    full_p = base_dir_path + "/" + new_path
                    result = self._resolve_path(full_p, follow_last_symlink)

                self._sym_depth = 0
                return result

            curr_inode_idx = next_idx

        return curr_inode_idx, None

    def _reconstruct_path(self, inode_idx):
        if inode_idx == 0: return ""
        path_parts = []
        curr = inode_idx
        while curr != 0:
            parent_idx = self.nodes[curr].dir_entries[".."]
            parent_node = self.nodes[parent_idx]
            for name, idx in parent_node.dir_entries.items():
                if idx == curr and name not in (".", ".."):
                    path_parts.append(name)
                    curr = parent_idx
                    break
        return "/" + "/".join(reversed(path_parts))

    def mkdir(self, path):
        p_idx, name = self._resolve_path(path)
        if p_idx == -1 or name is None:
            print(f"[!] Error: Invalid path '{path}'")
            return

        parent = self.nodes[p_idx]
        if name in parent.dir_entries:
            print(f"[!] Error: '{name}' already exists")
            return

        new_idx = self._alloc_inode(FT_DIR)
        if new_idx == -1:
            print("[!] Error: No inodes")
            return

        parent.dir_entries[name] = new_idx
        parent.ref_count += 1

        child = self.nodes[new_idx]
        child.dir_entries["."] = new_idx
        child.dir_entries[".."] = p_idx
        print(f"[+] Directory '{name}' created (Inode {new_idx})")

    def rmdir(self, path):
        p_idx, name = self._resolve_path(path, follow_last_symlink=False)
        if p_idx == -1 or name is None:
            print(f"[!] Error: Path '{path}' not found")
            return

        parent = self.nodes[p_idx]
        if name not in parent.dir_entries:
            print(f"[!] Error: '{name}' not found")
            return

        target_idx = parent.dir_entries[name]
        target = self.nodes[target_idx]

        if target.ftype != FT_DIR:
            print(f"[!] Error: '{name}' is not a directory")
            return

        if len(target.dir_entries) > 2:
            print(f"[!] Error: Directory '{name}' is not empty")
            return

        del parent.dir_entries[name]
        parent.ref_count -= 1

        target.ref_count = 0
        target.dir_entries.clear()
        print(f"[-] Directory '{name}' removed")

    def cd(self, path):
        if path == "/":
            self.cwd = 0
            print("[*] CWD changed to /")
            return

        idx, remaining = self._resolve_path(path)

        if remaining is not None:
            print(f"[!] Error: Path '{path}' not found")
            return

        if self.nodes[idx].ftype != FT_DIR:
            print(f"[!] Error: '{path}' is not a directory")
            return

        self.cwd = idx
        print(f"[*] CWD changed to Inode {idx}")

    def create(self, path):
        p_idx, name = self._resolve_path(path)
        if p_idx == -1 or name is None:
            print(f"[!] Error: Invalid path")
            return

        parent = self.nodes[p_idx]
        if name in parent.dir_entries:
            print(f"[!] Error: '{name}' already exists")
            return

        new_idx = self._alloc_inode(FT_REG)
        if new_idx == -1:
            print("[!] Error: No inodes")
            return

        parent.dir_entries[name] = new_idx
        print(f"[+] Created file '{name}' (Inode {new_idx})")

    def symlink(self, target_str, link_path):
        if len(target_str) > BLK_SZ:
            print("[!] Error: Symlink string too long")
            return

        p_idx, name = self._resolve_path(link_path)
        if p_idx == -1 or name is None:
            print(f"[!] Error: Invalid path")
            return

        parent = self.nodes[p_idx]
        if name in parent.dir_entries:
            print(f"[!] Error: '{name}' already exists")
            return

        new_idx = self._alloc_inode(FT_LINK)
        if new_idx == -1: return

        node = self.nodes[new_idx]
        node.sym_target = target_str

        parent.dir_entries[name] = new_idx
        print(f"[+] Symlink '{name}' -> '{target_str}' created")

    def link(self, src_path, dst_path):
        src_dir_idx, src_name = self._resolve_path(src_path, follow_last_symlink=False)

        target_inode = -1
        if src_name is None:
            target_inode = src_dir_idx
        else:
            if src_name in self.nodes[src_dir_idx].dir_entries:
                target_inode = self.nodes[src_dir_idx].dir_entries[src_name]

        if target_inode == -1:
            print(f"[!] Error: Source '{src_path}' not found")
            return

        if self.nodes[target_inode].ftype == FT_DIR:
            print(f"[!] Error: Cannot link to directory")
            return

        dst_dir_idx, dst_name = self._resolve_path(dst_path)
        if dst_dir_idx == -1 or dst_name is None:
            print(f"[!] Error: Invalid destination")
            return

        parent = self.nodes[dst_dir_idx]
        if dst_name in parent.dir_entries:
            print(f"[!] Error: Destination '{dst_name}' exists")
            return

        parent.dir_entries[dst_name] = target_inode
        self.nodes[target_inode].ref_count += 1
        print(f"[+] Hard link '{dst_name}' -> Inode {target_inode}")

    def unlink(self, path):
        p_idx, name = self._resolve_path(path, follow_last_symlink=False)
        if p_idx == -1 or name is None:
            print(f"[!] Error: Path not found")
            return

        parent = self.nodes[p_idx]
        if name not in parent.dir_entries:
            print(f"[!] Error: '{name}' not found")
            return

        target_idx = parent.dir_entries[name]
        target = self.nodes[target_idx]

        if target.ftype == FT_DIR:
            print(f"[!] Error: Cannot unlink directory (use rmdir)")
            return

        del parent.dir_entries[name]
        target.ref_count -= 1
        print(f"[-] Unlinked '{name}'. Refs: {target.ref_count}")
        self._check_delete(target_idx)

    def _check_delete(self, idx):
        node = self.nodes[idx]
        is_open = any(desc.inode_idx == idx for desc in self.descriptors.values())

        if node.ref_count <= 0 and not is_open:
            if node.ftype == FT_REG:
                print(f"    >>> GC: Freeing blocks for Inode {idx}")
                for i in range(DIRECT_CNT):
                    if node.direct[i] != 0:
                        self._release_block(node.direct[i])
                        node.direct[i] = 0
                if node.indirect != 0:
                    base = node.indirect * BLK_SZ
                    for j in range(PTRS_PER_BLK):
                        chunk = self.storage[base + j * 4: base + (j + 1) * 4]
                        ptr = struct.unpack('<I', chunk)[0]
                        if ptr != 0: self._release_block(ptr)
                    self._release_block(node.indirect)
                    node.indirect = 0
            node.file_size = 0
            node.ftype = FT_REG

    def ls(self, path="."):
        idx, remaining = self._resolve_path(path)
        if remaining is not None:
            print(f"[!] Error: Path '{path}' not found")
            return

        node = self.nodes[idx]
        if node.ftype != FT_DIR:
            print(f"{path} is not a directory")
            return

        print(f"\nListing for Inode {idx}:")
        print(f"{'NAME':<15} | {'TYPE':<4} | {'INODE':<5} | {'SIZE/TARGET'}")
        print("-" * 50)

        for name, entry_idx in node.dir_entries.items():
            entry_node = self.nodes[entry_idx]
            t_str = {FT_DIR: "DIR", FT_REG: "FILE", FT_LINK: "LINK"}[entry_node.ftype]
            extra = str(entry_node.file_size)
            if entry_node.ftype == FT_LINK:
                extra = f"-> {entry_node.sym_target}"
            print(f"{name:<15} | {t_str:<4} | {entry_idx:<5} | {extra}")
        print("-" * 50 + "\n")

    def open(self, path):
        p_idx, name = self._resolve_path(path)

        target_idx = -1
        if name is None:
            target_idx = p_idx
        else:
            parent = self.nodes[p_idx]
            if name in parent.dir_entries:
                target_idx = parent.dir_entries[name]

        if target_idx == -1:
            print(f"[!] Error: '{path}' not found")
            return -1

        node = self.nodes[target_idx]
        if node.ftype != FT_REG:
            print(f"[!] Error: Not a regular file")
            return -1

        fd = 0
        while fd in self.descriptors: fd += 1
        self.descriptors[fd] = FileDescriptor(target_idx, 0)
        print(f"[*] Opened '{path}' with FD {fd}")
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
            if desc.pos > node.file_size: node.file_size = desc.pos
        print(f"[>] Wrote {written} bytes. Size: {node.file_size}")

    def read(self, fd, size):
        if fd not in self.descriptors: return b""
        desc = self.descriptors[fd]
        node = self.nodes[desc.inode_idx]
        if desc.pos >= node.file_size: return b""
        to_read = min(size, node.file_size - desc.pos)
        result = bytearray()
        read_count = 0
        while read_count < to_read:
            log_blk = desc.pos // BLK_SZ
            offset_in_blk = desc.pos % BLK_SZ
            phys = self._get_phys_block(node, log_blk, alloc=False)
            chunk = min(to_read - read_count, BLK_SZ - offset_in_blk)
            if phys == 0:
                result.extend(b'\x00' * chunk)
            else:
                start = phys * BLK_SZ + offset_in_blk
                result.extend(self.storage[start: start + chunk])
            desc.pos += chunk
            read_count += chunk
        return bytes(result)

    def truncate(self, path, size):
        p_idx, name = self._resolve_path(path)

        target_idx = -1
        if name is None:
            target_idx = p_idx
        else:
            if name in self.nodes[p_idx].dir_entries:
                target_idx = self.nodes[p_idx].dir_entries[name]

        if target_idx == -1: return
        node = self.nodes[target_idx]
        if node.ftype == FT_REG:
            node.file_size = size
            print(f"[*] Truncated '{path}' to {size}")


def demo_scenario():
    fs = VirtualFileSystem(1024 * 1024, 200)

    print("--- 1. DIRECTORY TREE ---")
    fs.mkdir("usr")
    fs.mkdir("usr/bin")
    fs.mkdir("home")
    fs.mkdir("home/user")
    fs.ls("/")
    fs.ls("usr")

    print("--- 2. CREATING FILES IN SUBDIRS ---")
    fs.cd("home/user")
    fs.create("document.txt")
    fd = fs.open("document.txt")
    fs.write(fd, "Content inside home/user/document.txt")
    fs.close(fd)
    fs.ls(".")

    print("--- 3. RELATIVE PATHS & .. ---")
    fs.create("../../readme.root")
    fs.ls("/")

    print("--- 4. SYMBOLIC LINKS ---")
    fs.cd("/")
    fs.symlink("home/user/document.txt", "doc_link")
    fs.ls(".")

    print("\nReading through symlink:")
    fd = fs.open("doc_link")
    data = fs.read(fd, 100)
    print(f"Data: '{data.decode()}'")
    fs.close(fd)

    print("\nSymlink to directory:")
    fs.symlink("usr/bin", "bin_link")
    fs.cd("bin_link")
    fs.create("tool.exe")
    fs.ls(".")
    fs.ls("/usr/bin")

    print("--- 5. HARD LINKS & RMDIR ---")
    fs.cd("/")
    fs.link("home/user/document.txt", "hard_ref")
    fs.rmdir("home/user")

    fs.unlink("home/user/document.txt")
    fs.rmdir("home/user")
    fs.ls("home")

    print("--- 6. SYMLINK LOOPS ---")
    fs.symlink("loop_a", "loop_b")
    fs.symlink("loop_b", "loop_a")
    fs.open("loop_a")

    print("\n=== DEMO FINISHED ===")


if __name__ == "__main__":
    demo_scenario()