# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM
#
# BkitTEvSim release
# Source Code License Grant: The authors hereby grant to Licensee
# personal permission to use and modify the Licensed Source Code
# for the sole purpose of studying while attending the course CO3007.
#
# LadderQueue - parallel discrete event simulation.
#
"""
LadderQueue - A scalable priority queue for parallel discrete event simulation.

Based on the Ladder Queue data structure optimized for PDES simulations.

# Tang, Wai Teng, Rick Siow Mong Goh, and Ian Li-Jin Thng. 
# "Ladder queue: An O (1) priority queue structure for large-scale discrete event simulation."
# ACM Transactions on Modeling and Computer Simulation (TOMACS) 15.3 (2005).
"""
from __future__ import annotations
from typing import Generic, TypeVar, List, Optional, Dict
from collections import defaultdict
import contextlib
import math
import threading

# Binary search library
import bisect

from ..core.event import Event

T = TypeVar('T', bound=Event)


class LadderQueue(Generic[T]):
    """
    A Ladder Queue implementation.
       
    Attributes:
        bucket_width: Time range covered by each bucket.
        num_buckets: Number of buckets in the ladder (circular buffer).
        _buckets: A dictionary mapping bucket index to list of events
        _bucket_boundaries: A sorted list of bucket boundaries (timestamps) bucket min timestamps
        _min_bucket_idx: Current minimum bucket index for fast access
        _max_bucket_idx: Current maximum bucket index for fast access
        _entry_count: Entry counter
    """
    
    def __init__(
        self,
        bucket_width: float = 1.0,
        num_buckets: int = 1024,
        thread_safe: bool = True,
    ):
        """Initialize the Ladder Queue.
        
        Args:
            bucket_width: Time range covered by each bucket. Defaults to 1.0.
            num_buckets: Number of buckets in the ladder (circular buffer). Defaults to 1024.
            thread_safe: Whether to synchronize operations with an RLock. Defaults to True.
        """
        self.bucket_width = bucket_width
        self.num_buckets = num_buckets
        self._buckets: Dict[int, List[T]] = defaultdict(list)
        self._bucket_boundaries: List[float] = []  
        self._min_bucket_idx: Optional[int] = None
        self._max_bucket_idx: Optional[int] = None
        self._entry_count = 0
        self._lock = threading.RLock() if thread_safe else contextlib.nullcontext()
        self._size = 0
    
    def _get_bucket_index(self, timestamp: float) -> int:
        """Calculate monotonic bucket index for a given timestamp.
        
        Args:
            timestamp: The timestamp to calculate bucket index for.
            
        Returns:
            The monotonic bucket index for the given timestamp.
        """
        # Avoid `% self.num_buckets`: modulo wraparound maps t >= num_buckets * bucket_width
        # back onto lower indices, causing future events to pop before earlier ones.
        # Unbounded floor indexing in the sparse `_buckets` dict preserves epoch causality.
        return math.floor(timestamp / self.bucket_width)
    
    def _get_bucket_min_time(self, bucket_idx: int) -> float:
        """Get the minimum timestamp for a bucket index.
        
        Args:
            bucket_idx: The bucket index.
            
        Returns:
            The minimum timestamp for the given bucket index.
        """
        return bucket_idx * self.bucket_width
    
    def push(self, item: T) -> None:
        """Add an event to the appropriate bucket.
        
        Args:
            item: The event to add to the queue.
        """
        ts = item.timestamp
        if ts != ts:  # NaN check
            raise ValueError("timestamp cannot be NaN")
        
        with self._lock:
            bucket_idx = self._get_bucket_index(ts)
            bucket = self._buckets[bucket_idx]
            is_new_bucket = not bucket

            # Insert in timestamp order within bucket (with entry count tiebreaker)
            entry = (ts, self._entry_count, item)
            bisect.insort(bucket, entry)

            if is_new_bucket:
                # Update min, max, and sorted bucket boundaries only when creating a bucket
                if self._min_bucket_idx is None or bucket_idx < self._min_bucket_idx:
                    self._min_bucket_idx = bucket_idx
                if self._max_bucket_idx is None or bucket_idx > self._max_bucket_idx:
                    self._max_bucket_idx = bucket_idx
                bisect.insort(self._bucket_boundaries, bucket_idx)

            self._entry_count += 1
            self._size += 1

    def _refresh_min_max(self) -> None:
        if self._bucket_boundaries:
            self._min_bucket_idx = self._bucket_boundaries[0]
            self._max_bucket_idx = self._bucket_boundaries[-1]
        else:
            self._min_bucket_idx = None
            self._max_bucket_idx = None

    def _drop_bucket(self, idx: int) -> None:
        """Remove a bucket and refresh min/max from the boundaries.

        Args:
            idx: The bucket index to remove.
        """
        self._buckets.pop(idx, None)

        boundaries = self._bucket_boundaries
        if boundaries and boundaries[0] == idx:
            del boundaries[0]
        else:
            i = bisect.bisect_left(boundaries, idx)
            if i < len(boundaries) and boundaries[i] == idx:
                del boundaries[i]

        # Update min/max bucket boundaries 
        self._refresh_min_max()
    
    def pop(self) -> Optional[T]:
        """Get the item.
        
        Returns:
            The returned item.
        """
        with self._lock:
            if self._size == 0:
                return None
            
            # Find the minimum non-empty bucket
            while self._min_bucket_idx is not None:
                idx = self._min_bucket_idx
                bucket = self._buckets.get(idx)
                if not bucket:
                    # Bucket is empty, remove and continue
                    self._drop_bucket(idx)
                    continue

                if len(bucket) == 1:
                    _, _, item = bucket.pop()
                    self._size -= 1
                    self._drop_bucket(idx)
                    return item

                _, _, item = bucket.pop(0)
                self._size -= 1
                return item
            
            # Queue is empty
            return None

    def pop_events_after(self, timestamp: float) -> List[T]:
        """Pop and return all events strictly after the given timestamp.
        
        Args:
            timestamp: The timestamp threshold.
            
        Returns:
            List of removed events with timestamp > threshold.
        """
        with self._lock:
            removed = []
            if self._size == 0:
                return removed
            
            # Monotonic bucket index guarantees all entries in bucket_idx > target_bucket
            # have timestamp > threshold, and no entry in bucket_idx < target_bucket does.
            target_bucket = self._get_bucket_index(timestamp)
            
            for bucket_idx in sorted(self._buckets.keys()):
                if bucket_idx > target_bucket:
                    bucket = self._buckets[bucket_idx]
                    for _, _, item in bucket:
                        removed.append(item)
                    self._size -= len(bucket)
                    self._drop_bucket(bucket_idx)
                elif bucket_idx == target_bucket:
                    bucket = self._buckets[bucket_idx]
                    new_bucket = []
                    for entry in bucket:
                        if entry[0] > timestamp:
                            removed.append(entry[2])
                            self._size -= 1
                        else:
                            new_bucket.append(entry)
                    if new_bucket:
                        self._buckets[bucket_idx] = new_bucket
                    else:
                        self._drop_bucket(bucket_idx)

            return removed

    def remove_events_after(self, timestamp: float) -> List[T]:
        """Deprecated: use pop_events_after()."""
        return self.pop_events_after(timestamp)

    def _peek_min_entry(self) -> Optional[tuple]:
        """Return the smallest (timestamp, entry_count, item) tuple, dropping empty buckets."""
        if self._size == 0:
            return None
        # Empty buckets left behind by pop_events_after or prior pops would stall
        # _min_bucket_idx; pruning them advances _min_bucket_idx to the next live bucket.
        while self._min_bucket_idx is not None:
            idx = self._min_bucket_idx
            bucket = self._buckets.get(idx)
            if bucket:
                return bucket[0]
            self._drop_bucket(idx)
        return None

    def peek(self) -> Optional[T]:
        """Return the event with the smallest timestamp without removing it.
        
        Returns:
            The event with the smallest timestamp, or None if queue is empty.
        """
        with self._lock:
            entry = self._peek_min_entry()
            return entry[2] if entry is not None else None
    
    def peek_timestamp(self) -> Optional[float]:
        """Return the smallest timestamp in the queue without removing its event.
        
        Returns:
            The smallest timestamp, or None if queue is empty.
        """
        with self._lock:
            entry = self._peek_min_entry()
            return entry[0] if entry is not None else None



    
    def is_empty(self) -> bool:
        """Check if the queue is empty.
        
        Returns:
            True if queue is empty, False otherwise.
        """
        with self._lock:
            return self._size == 0
    
    def size(self) -> int:
        """Return the number of events in the queue.
        
        Returns:
            Number of events in the queue.
        """
        with self._lock:
            return self._size
    
    def clear(self) -> None:
        """Remove all events from the queue."""
        with self._lock:
            self._buckets.clear()
            self._bucket_boundaries.clear()
            self._min_bucket_idx = None
            self._max_bucket_idx = None
            self._size = 0
            self._entry_count = 0
    
    def __len__(self) -> int:
        """Return the number of events in the queue.
        
        Returns:
            Number of events in the queue.
        """
        with self._lock:
            return self._size
    
    def __bool__(self) -> bool:
        """Check if the queue is non-empty.
        
        Returns:
            True if queue has events, False otherwise.
        """
        with self._lock:
            return self._size > 0
    
    def __repr__(self) -> str:
        with self._lock:
            return f"LadderQueue(size={self._size}, buckets={len(self._buckets)})"